"""The model sees task-scoped integer refs. URLs stay on the executor side."""

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from time import monotonic
from typing import Any
from urllib.parse import urlsplit

from django.utils import timezone

from ... import history, job_details, search, web_jobs
from ...contracts import SearchSpec
from ...models import AgentEvidence, AgentTask, DiscoveredSource
from ..intent import safe_input
from .browser import Browser, clean, public_url

MAX_PAGES = 30
MAX_SOURCES = 8
MAX_LINKS = 64


@dataclass
class Observation:
    summary: str
    data: dict[str, Any] = field(default_factory=dict)
    links: list[tuple[str, str]] = field(default_factory=list)
    web: dict[str, Any] | None = None
    page: dict[str, Any] | None = None
    save_excerpts: bool = False
    local: bool = False


def local_results(
    spec: SearchSpec, scope: str
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    rows, _ = search.permitted_rows(scope, spec)
    records, conflicts = search.ranked(rows, spec, timezone.now())
    ordered = sorted(records.values(), key=lambda r: r["sort"])
    matches = sum(r["best"].state == "matches" for r in ordered)
    cards = [
        {
            "id": str(r["row"].pk),
            "title": r["row"].title,
            "company": r["row"].company,
            "state": r["best"].state,
            "score": r["ranking"]["score"],
            "reasons": r["best"].reasons,
        }
        for r in ordered[:10]
    ]
    return cards, {
        "matches": matches,
        "uncertain": len(records) - matches,
        "conflicts": conflicts,
    }


def refs(task: AgentTask) -> list[dict[str, Any]]:
    return [
        {
            "ref": item.pk,
            "title": item.title,
            "site": urlsplit(item.url).netloc,
            "visited": item.visited,
        }
        for item in task.links.order_by("-pk")[:20]
    ]


def remember(task: AgentTask, obs: Observation) -> None:
    """Called under the task revision lock, only after external I/O has completed."""
    if obs.local:
        task.stats["local"] = obs.data
    if obs.web is not None:
        task.stats["web"] = obs.data
        if saved := history.web_snapshot(obs.web):
            task.session.web_snapshot = saved
            task.session.web_at = timezone.now()
            task.session.online = True
    links = {l.url: l for l in task.links.all()}
    hosts = {urlsplit(url).netloc for url in links} - job_details.SITES.keys()

    def add(raw: str, title: str) -> DiscoveredSource | None:
        url = public_url(raw)
        if not url:
            return None
        if url in links:
            return links[url]
        host = urlsplit(url).netloc
        if len(links) >= MAX_LINKS or (
            host not in job_details.SITES
            and host not in hosts
            and len(hosts) >= MAX_SOURCES
        ):
            return None
        if host not in job_details.SITES:
            hosts.add(host)
        links[url] = DiscoveredSource.objects.create(
            task=task, url=url, title=clean(title, 160) or host
        )
        return links[url]

    if obs.page:
        page = obs.page
        source = add(page["url"], page["title"])
        if source:
            source.visited = True
            source.save(update_fields=["visited"])
            if obs.save_excerpts and page["excerpts"]:
                AgentEvidence.objects.update_or_create(
                    source=source,
                    defaults={
                        "title": page["title"] or source.title,
                        "excerpts": page["excerpts"],
                        "checked": timezone.now(),
                    },
                )
    added = []
    for url, title in obs.links:
        if link := add(url, title):
            added.append(
                {"ref": link.pk, "title": link.title, "site": urlsplit(link.url).netloc}
            )
        if len(added) >= 12:
            break
    if obs.links:
        obs.data["links"] = added


def available(task: AgentTask, initial: bool, opened: bool) -> list[str]:
    if initial:
        return ["update_requirements"]
    if not task.plan.get("spec"):
        return ["ask_user"]
    names = ["ask_user", "search_local", "get_search_stats", "list_sources"]
    if task.stats.get("local") is not None:
        names.extend(["evaluate_jobs", "rank_jobs"])
    if task.stats or task.links.exists():
        names.append("finish_task")
    if web_jobs.enabled() and task.session.scope == "china":
        if "web" not in task.stats:
            names.append("search_web")
        if task.links.count() < MAX_LINKS:
            names.append("discover_sources")
        if task.pages < MAX_PAGES:
            if task.links.exists():
                names.extend(["browser_open", "verify_job"])
            if opened:
                names.extend(["browser_interact", "browser_snapshot", "extract_jobs"])
    return names


class Executor:
    def __init__(self, deadline: float, active: Callable[[], bool], pages: int) -> None:
        self.deadline = deadline
        self.initial_pages = pages
        self.browser = Browser(deadline, MAX_PAGES - pages)
        self.active = active

    def close(self) -> None:
        self.browser.close()

    def execute(self, task: AgentTask, name: str, args: dict[str, Any]) -> Observation:
        spec = SearchSpec.model_validate(task.plan["spec"])
        if name in ("search_local", "evaluate_jobs", "rank_jobs"):
            _, stats = local_results(spec, task.session.scope)
            return Observation(
                f"本地结构化条件匹配 {stats['matches']} 个，待确认 {stats['uncertain']} 个",
                stats,
                local=True,
            )
        if name == "get_search_stats":
            return Observation("检查各渠道结果与待核实条件", task.stats.copy())
        if name == "list_sources":
            return Observation(
                "查看已知平台和候选入口",
                {"sites": list(job_details.SITES), "links": refs(task)},
            )
        if name == "search_web":
            web = web_jobs.search(
                spec, active=lambda: monotonic() < self.deadline and self.active()
            )
            items = web["items"]
            counts = {
                "status": web["status"],
                "shown": len(items),
                "title_verified": sum(bool(x["verified"]) for x in items),
            }
            return Observation(
                f"原有分站搜索 · {len(items)} 个岗位线索",
                counts,
                [(i["url"], i["title"]) for i in items],
                web=web,
            )
        if name == "discover_sources":
            query = args["query"]
            if (
                not safe_input(query)
                or not re.fullmatch(r"(?:[\w .+#-]|site:[a-zA-Z0-9.-]{3,80})+", query)
                or re.search(r"本人|我有|地址|个人|住在|年经验|岁", query)
            ):
                raise ValueError("invalid query")
            rows = web_jobs.discover(query + " 招聘")
            links = [
                (u, t)
                for r in rows
                if isinstance(r, dict)
                and isinstance(t := r.get("title"), str)
                and isinstance(u := r.get("url"), str)
                and public_url(u)
                and clean(t)
            ]
            return Observation("探索企业官网和行业招聘入口", links=links)
        if name in ("browser_open", "verify_job"):
            link = task.links.filter(pk=args["ref"]).first()
            if not link:
                raise ValueError("invalid ref")
            if name == "verify_job":
                if not job_details.destination(link.url):
                    raise ValueError("not a known platform")
                detail = job_details.verify(link.url)
                return Observation(
                    "核对原站标题与城市",
                    {
                        "status": detail.status,
                        "title": clean(detail.title),
                        "city": clean(detail.city),
                    },
                )
            page = self.browser.call("open", url=link.url)
        elif name == "browser_interact":
            op = args["action"]
            value = args.get("value", "")
            if op in ("fill", "select") and (
                not safe_input(value) or not re.fullmatch(r"[\w .+#-]{1,48}", value)
            ):
                raise ValueError("invalid value")
            if op in ("fill", "select", "click") and not args.get("element"):
                raise ValueError("missing element")
            page = self.browser.call(**args)
        elif name in ("browser_snapshot", "extract_jobs"):
            page = self.browser.call("snapshot")
        else:
            raise ValueError("unknown tool")
        return Observation(
            ("提取公开片段 · " if name == "extract_jobs" else "浏览 · ")
            + page["title"],
            {k: page[k] for k in ("title", "controls", "lines", "excerpts")},
            page["links"],
            page=page,
            save_excerpts=name in ("browser_open", "extract_jobs"),
        )
