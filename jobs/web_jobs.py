"""Per-platform search, bounded title classification and public detail checks."""

import http.client
import json
import os
import re
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass
from datetime import date, timedelta
from itertools import batched, zip_longest
from threading import Lock
from typing import Any
from urllib.parse import urlsplit

from django.utils import timezone

from .contracts import CITIES, ROLES, SKILLS, SearchSpec
from .deepseek import classify, private_text
from .job_details import (
    CLOSED,
    SITES,
    Detail,
    destination,
    locations,
    short_title,
    verify,
)

_SEARCH = ThreadPoolExecutor(max_workers=8, thread_name_prefix="job-search")
_CHECK = ThreadPoolExecutor(max_workers=8, thread_name_prefix="job-check")
NETWORK_ERRORS = (
    OSError,
    http.client.HTTPException,
    ValueError,
    TypeError,
    KeyError,
    RecursionError,
)
_lock = Lock()
_used = 0
WINDOW = timedelta(days=30)


def limit() -> int:
    try:
        return int(os.getenv("JSA_WEB_LIMIT", "0"))
    except ValueError:
        return 0


def enabled() -> bool:
    return limit() > 0 and bool(os.getenv("DEEPSEEK_API_KEY", "").strip())


def _request(query: str) -> list[Any]:
    conn = http.client.HTTPSConnection("api.deepseek.com", timeout=6)
    try:
        conn.request(
            "POST",
            "/v1/tools/search",
            body=json.dumps({"query": query, "count": 40, "need_content": False}),
            headers={
                "Authorization": "Bearer " + os.environ["DEEPSEEK_API_KEY"].strip(),
                "Content-Type": "application/json",
            },
        )
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError
        raw = response.read(1_000_001)
        if len(raw) > 1_000_000:
            raise ValueError
        results = json.loads(raw)["results"]
        if not isinstance(results, list):
            raise TypeError
        return results[:40]
    finally:
        conn.close()


@dataclass
class Candidate:
    host: str
    link: str
    title: str
    role: str
    date: str
    cities: list[str]
    literal: bool


def _candidate(
    row: Any, host: str, today: date, roles: list[str], seen: set[str]
) -> Candidate | str:
    if not isinstance(row, dict):
        return "字段无效"
    title, url, summary = row.get("title"), row.get("url"), row.get("summary", "")
    if (
        not isinstance(title, str)
        or not isinstance(url, str)
        or not isinstance(summary, str)
    ):
        return "字段无效"
    dest = destination(url)
    if not dest or urlsplit(url).netloc != host:
        return "非本站单岗链接"
    try:
        published = date.fromisoformat(str(row.get("date", ""))[:10])
    except ValueError:
        return "日期缺失"
    if not today - WINDOW <= published <= today:
        return "超出日期范围"
    if not title.strip() or len(title) > 200 or private_text(title):
        return "标题无效"
    if CLOSED.search(title + "\n" + summary):
        return "已停止招聘"
    link = dest[1]
    if link in seen:
        return "重复链接"
    seen.add(link)
    role = short_title(title)
    if not role or re.search(r"招聘信息$|招聘网|职位列表", role):
        return "缺少职位名称"
    if roles == ["head_chef"] and re.search(
        r"副|助理|sous|assistant|de partie|commis|领班", role, re.IGNORECASE
    ):
        return "职级不符"
    literal = not roles or any(
        term.casefold() in role.casefold() for k in roles for term in ROLES.get(k, (k,))
    )
    # An address line can supply missing city evidence, never an arbitrary mention.
    cities = locations(title.split("】")[0])
    if not cities:
        for line in summary[:280].splitlines():
            if host.startswith("careers.") or re.match(
                r"^[-\s]*(?:(?:工作地点|工作地区|地点)[：:]\s*)?(?:上海|杭州|北京|深圳|广州)(?:市|[-\s]|$)",
                line,
            ):
                cities = locations(line)
                if cities:
                    break
    return Candidate(
        host, link, title.strip(), role, published.isoformat(), cities, literal
    )


def reserve(sites: list[str]) -> list[str]:
    global _used
    with _lock:
        selected = sites[: max(0, limit() - _used)]
        _used += len(selected)
        return selected


def discover(query: str) -> list[Any]:
    if not enabled() or private_text(query) or not reserve(["discovery"]):
        raise ValueError("discovery unavailable")
    return _request(query)


def _parallel_sites(
    sites: list[str], terms: str, today: date, roles: list[str], stats: dict[str, Any]
) -> list[Candidate]:
    selected = reserve(sites)
    pending = {
        host: _SEARCH.submit(
            _request, f"{terms} 招聘 site:{host} after:{today - WINDOW}"
        )
        for host in selected
    }
    if not pending:
        return []
    done, _ = wait(pending.values(), timeout=7)
    by_site: list[list[Candidate]] = []
    for host, future in pending.items():
        stat = stats[host]
        if future not in done:
            future.cancel()
            stat["state"] = "超时"
            continue
        try:
            rows = future.result()
        except TimeoutError:
            stat["state"] = "超时"
            continue
        except NETWORK_ERRORS:
            stat["state"] = "请求失败"
            continue
        stat.update(state="完成" if rows else "未搜到", returned=len(rows))
        seen: set[str] = set()
        choices = []
        for row in rows:
            c = _candidate(row, host, today, roles, seen)
            if isinstance(c, str):
                stat["reasons"][c] += 1
            else:
                choices.append(c)
        choices.sort(key=lambda c: (c.literal, c.date), reverse=True)
        by_site.append(choices)
    # Interleave hosts so one site's slow responses cannot fill the check pool.
    return [c for group in zip_longest(*by_site) for c in group if c is not None]


def _dedup_key(
    company: str, role: str, cities: list[str]
) -> tuple[str, str, str] | None:
    if not company or len(cities) != 1:
        return None

    def clean(value: str) -> str:
        return re.sub(r"[\s·()（）,，_-]+", "", value.casefold())

    name = clean(company)
    if len(name) < 4:
        return None
    # Only collapse exact role aliases, never remove seniority or specialty.
    normalized = next((k for k, v in ROLES.items() if role.casefold() in v), role)
    return name, clean(normalized), cities[0]


def _checked(
    c: Candidate, detail: Detail, requested: list[str]
) -> dict[str, Any] | str:
    if detail.status == "closed":
        return "详情已下线"
    if detail.status == "invalid":
        return "无效链接"
    verified = False
    found = c.cities
    if detail.status == "ok":
        if detail.city:
            found = locations(detail.city)
            if requested and not set(requested).intersection(found):
                return "详情地点不符"
        a, b = (re.sub(r"\s+", "", s.casefold()) for s in (detail.title, c.role))
        if not a or a != b:
            return "详情职位不符"
        verified = bool(detail.city or not requested)
    if requested and not set(requested).intersection(found):
        return "地点不符" if found else "未能核实地点"
    return {
        "url": c.link,
        "source": SITES[c.host][0],
        "title": c.title,
        "location": "、".join(found),
        "page_date": c.date,
        "verified": verified,
        "company": detail.company if verified else "",
        "alternatives": [],
    }


def _collect(
    candidates: list[Candidate],
    words: list[str],
    cities: list[str],
    stats: dict[str, Any],
    result: dict[str, Any],
    active: Callable[[], bool] | None = None,
) -> None:
    # Each request has its own timeout. Never cancel candidates still in the queue.
    tasks = (
        [(c, _CHECK.submit(verify, c.link)) for c in candidates] if not active else []
    )
    # Agent tasks may be stopped. Submit at most one small wave ahead.
    if active:
        for wave in batched(candidates, 8):
            if not active():
                break
            tasks.extend((c, _CHECK.submit(verify, c.link)) for c in wave)
            wait([future for _, future in tasks[-len(wave) :]])
    ready = []
    for batch in batched(tasks, 48):
        if active and not active():
            break
        ids = classify(words, [c.role[:80] for c, _ in batch])
        if ids is not None:
            result["semantic"] = True
        for i, (c, future) in enumerate(batch):
            stat = stats[c.host]
            try:
                detail = future.result()
            except NETWORK_ERRORS:
                detail = Detail("unavailable")
            stat["attempted"] += 1
            item = _checked(c, detail, cities)
            if not c.literal and (ids is None or i not in ids):
                stat["reasons"]["职位不符" if ids is not None else "关键词未匹配"] += 1
            elif isinstance(item, str):
                stat["reasons"][item] += 1
            else:
                ready.append((c, item))
    ready.sort(key=lambda pair: (pair[1]["verified"], pair[0].date), reverse=True)
    unique: dict[tuple[str, str, str], dict[str, Any]] = {}
    for c, item in ready:
        stat = stats[c.host]
        key = _dedup_key(item["company"], c.role, locations(item["location"]))
        if key and key in unique:
            main = unique[key]
            main["alternatives"].append({"url": c.link, "source": item["source"]})
            stat["reasons"][
                "跨站合并" if main["source"] != item["source"] else "同站合并"
            ] += 1
        elif len(result["items"]) >= 10:
            stat["reasons"]["超出展示上限"] += 1
        else:
            if key:
                unique[key] = item
            result["items"].append(item)
            stat["shown"] += 1
            stat["verified"] += int(item["verified"])


def search(
    spec: SearchSpec, *, active: Callable[[], bool] | None = None
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "status": "disabled",
        "items": [],
        "platforms": [],
        "semantic": False,
    }
    if not enabled():
        return result
    must = spec.must
    codes = {code for w in must.work_options_any for code in w.city_any}
    cities = [name for name, code in CITIES.items() if code in codes]
    roles = must.role_any or [s for s in must.skills_all if s in SKILLS]
    words = [ROLES.get(key, (key,))[0] for key in roles]
    if not (cities or words) or any(
        private_text(w) or not re.fullmatch(r"[\w .+#-]{1,48}", w) for w in words
    ):
        return result

    today = timezone.localdate()
    sites = sorted(SITES, key=lambda host: not host.startswith("www."))
    stats: dict[str, dict[str, Any]] = {
        host: {
            "name": SITES[host][0],
            "state": "额度不足",
            "returned": 0,
            "attempted": 0,
            "shown": 0,
            "verified": 0,
            "reasons": Counter(),
        }
        for host in sites
    }
    terms = " ".join(cities + words)
    candidates = _parallel_sites(sites, terms, today, roles, stats)
    if candidates:
        _collect(candidates, words, cities, stats, result, active)
    for stat in stats.values():
        stat["reasons"] = dict(stat["reasons"])
    result["platforms"] = list(stats.values())
    states = {s["state"] for s in stats.values()}
    if result["items"]:
        result["status"] = "ready"
    elif states == {"额度不足"}:
        result["status"] = "limited"
    elif states.intersection({"完成", "未搜到"}):
        result["status"] = "empty"
    else:
        result["status"] = "failed"
    return result
