"""No external I/O inside the write transaction."""

import datetime as dt
import hashlib
import re
import time
import uuid
from http.client import HTTPException
from typing import Any

from django.utils import timezone

from . import himalayas, partners, stapply, yubhub
from .facts import monthly
from .lifecycle import Page, apply_page, begin, fail
from .models import Posting, Source, SyncRun
from .sources import DEMO, LIVE, allowed, policy, prune, register

# Names and data created for the development fixture. No external targets.
SAMPLES = {
    "demo-local": [
        ("hz-01", "数据分析师", "澄川科技", "CN-Hangzhou", ["Excel", "SQL", "Python"]),
        ("sh-02", "商业数据分析师", "蓝屿出行", "CN-Shanghai", ["Excel", "Tableau"]),
        ("hz-03", "后端工程师", "木禾云", "CN-Hangzhou", ["Python", "SQL"]),
        ("bj-04", "产品经理", "栖原设计", "CN-Beijing", ["Excel"]),
    ],
    "demo-remote": [
        ("rm-01", "Data Analyst", "Northline Studio", "", ["Excel", "SQL"]),
        ("rm-02", "Backend Engineer", "Orbit Works", "", ["Go", "Python"]),
    ],
}


def demo_facts(key: str, city: str) -> dict[str, Any]:
    wages = {
        "hz-01": "25–35K·14薪",
        "sh-02": "20-30K",
        "hz-03": "30K",
        "bj-04": "最高 24K",
    }
    variant: dict[str, Any] = {
        "city": city,
        "mode": "onsite" if city else "remote",
        "path": "fixture." + key,
    }
    if city:
        variant["salary"] = monthly(wages[key])
    else:
        variant.update(countries=["CN"], offsets=[8])
    places = [variant]
    if key == "sh-02":
        places.append(
            {
                "city": "CN-Beijing",
                "mode": "hybrid",
                "salary": monthly("22-29K"),
                "path": "fixture.sh-02.hybrid",
            }
        )
    low, high = (501, 1000) if key == "hz-01" else (201, 500)
    return {
        "entity": key,
        "requisition": key,
        "department": "示例业务部",
        "variants": places,
        "skills_complete": True,
        "profile": {
            "entity": key,
            "low": low,
            "high": high,
            "trusted": True,
            "as_of": timezone.localdate().isoformat(),
            "reference": "模拟企业披露",
        },
        "experience": [
            {
                "scope": "development" if key in ("hz-03", "rm-02") else "general",
                "min_months": 36,
                "max_months": 60,
            }
        ],
        "paths": {
            "skills": "fixture.skills",
            "profile": "fixture.company",
            "experience": "fixture.requirements",
        },
    }


def samples(source: Source) -> list[Posting]:
    now = timezone.now()
    return [
        Posting(
            id=uuid.uuid5(
                uuid.NAMESPACE_URL, f"jsa:{source.key}:{key}:{source.policy_version}"
            ),
            source=source,
            external_id=key,
            version=source.policy_version,
            title=title,
            facts=demo_facts(key, city),
            company=org,
            city=city,
            remote=not city,
            skills=skills,
            checked_at=now,
            valid_until=min(source.expires_at, now + dt.timedelta(days=7)),
        )
        for key, title, org, city, skills in SAMPLES[source.key]
    ]


def safe_label(value: object, limit: int) -> bool:
    return (
        isinstance(value, str)
        and 0 < len(value.strip()) <= limit
        and not re.search(r"[@<>\x00-\x1f]|\d{8}", value)
    )


def remote_facts(item: dict[str, Any]) -> dict[str, Any]:
    raw = item.get("locationRestrictions")
    # The API guarantees the China condition only, not normalized codes for other countries.
    variant: dict[str, Any] = {
        "mode": "remote",
        "countries": [] if not raw else ["CN"],
        "offsets": item["timezoneRestrictions"],
        "path": "locationRestrictions / timezoneRestrictions",
    }
    if raw and len(raw) > 1:
        variant["partial_countries"] = True
    if (
        item.get("currency")
        and item.get("salaryPeriod")
        and any(
            type(item.get(k)) is int and item[k] > 0 for k in ("minSalary", "maxSalary")
        )
    ):
        variant["salary"] = {
            "currency": item["currency"],
            "period": {"monthly": "month", "annual": "year", "hourly": "hour"}.get(
                item["salaryPeriod"], item["salaryPeriod"]
            ),
            "basis": "unknown",
            "low": item.get("minSalary") or None,
            "high": item.get("maxSalary") or None,
        }
    date = item.get("pubDate")
    return {
        "posted_at": dt.datetime.fromtimestamp(date, dt.UTC).isoformat()
        if type(date) is int and 0 < date <= timezone.now().timestamp()
        else None,
        "variants": [variant],
        "paths": {
            "salary": "minSalary / maxSalary / salaryPeriod / currency",
            "company": "companyName",
            "role": "title",
        },
    }


def refresh_details(
    source: Source, rows: list[dict[str, Any]]
) -> list[tuple[dict[str, Any], int]]:
    """An expired page supplies IDs only. A fresh job response supplies every field."""
    from .lifecycle import signal

    checked: set[str] = set()
    fresh = []
    started = time.monotonic()
    for original in rows:
        if len(checked) >= 3 or time.monotonic() - started >= 5:
            break
        guid = original.get("guid")
        if (
            not isinstance(guid, str)
            or not himalayas.permitted_url(guid)
            or guid in checked
        ):
            continue
        checked.add(guid)
        current = Source.objects.get(pk=source.pk)
        if current.policy_version != source.policy_version or not allowed(
            current, "fetch"
        ):
            raise PermissionError
        try:
            job, meta = himalayas.request(
                "/jobs/api" + guid.removeprefix("https://himalayas.app")
            )
            left = 900 - himalayas.age(meta)
        except himalayas.JobStatus as exc:
            if exc.code == 429:
                break
            for p in Posting.objects.filter(
                source=source, version=current.policy_version, attribution_url=guid
            ):
                signal(p, str(exc.code))
            continue
        except (HTTPException, OSError, ValueError, TypeError, OverflowError):
            continue
        data = job.get("job")
        if left > 0 and isinstance(data, dict) and data.get("guid") == guid:
            fresh.append((data, left))
    if not fresh:
        raise ValueError("stale response")
    return fresh


def fetch(source: Source, number: int = 1) -> list[Posting]:
    if not allowed(source, "fetch"):
        raise PermissionError
    if source.key in partners.PARTNERS:
        return partners.fetch(source)
    if source.key in stapply.FILES:
        raise ValueError("use import_stapply")
    if source.key in yubhub.FEEDS:
        city = yubhub.FEEDS[source.key]
        feed = yubhub.read_feed(city)
        if feed.get("x-rights") != yubhub.RIGHTS:
            policy(source.key, "revoked")
            raise PermissionError
        return yubhub.normalize(source, feed)
    if source.key != LIVE:
        return samples(source)
    now = timezone.now()
    rows, meta = himalayas.page(number)
    # Never extend the life of an old cached response by another hour.
    remaining = 3600 - himalayas.age(meta)
    candidates = (
        [(x, remaining) for x in rows]
        if remaining > 0
        else refresh_details(source, rows)
    )
    result = []
    for item, ttl in candidates:
        url = item.get("guid")
        link = item.get("applicationLink")
        expiry = item.get("expiryDate")
        if not (
            himalayas.eligible(item)
            and himalayas.valid_pair(url, link)
            and isinstance(url, str)
            and isinstance(link, str)
            and len(link) <= 600
            and safe_label(item.get("title"), 200)
            and safe_label(item.get("companyName"), 140)
            and type(expiry) is int
            and expiry > now.timestamp()
        ):
            continue
        result.append(
            Posting(
                source=source,
                version=source.policy_version,
                external_id=hashlib.sha256(url.encode()).hexdigest(),
                title=item["title"],
                facts=remote_facts(item),
                deadline=dt.datetime.fromtimestamp(expiry, dt.UTC),
                company=item["companyName"],
                remote=True,
                link=link,
                attribution_url=url,
                checked_at=now,
                valid_until=min(
                    source.expires_at,
                    now + dt.timedelta(seconds=ttl),
                    dt.datetime.fromtimestamp(expiry, dt.UTC),
                ),
            )
        )
    return result


def commit(run: SyncRun, rows: list[Posting]) -> None:
    apply_page(run, Page(rows, snapshot=str(run.pk)))


def sync(key: str, *, pages: int = 1, resume: bool = False) -> int:
    if pages not in (1, 2) or (key != LIVE and pages != 1):
        raise ValueError("unsupported page budget")
    prune()
    source = register(key)
    if not allowed(source, "fetch"):
        return 0
    if (
        key in yubhub.FEEDS
        and source.checked_at
        and timezone.now() - source.checked_at < dt.timedelta(hours=1)
    ):
        return 0
    if (
        key in partners.PARTNERS
        and SyncRun.objects.filter(
            source=source, started__gt=timezone.now() - dt.timedelta(hours=12)
        ).exists()
    ):
        return 0
    run = begin(
        source,
        "all"
        if key in DEMO
        else "CN-reviewed"
        if key in partners.PARTNERS
        else yubhub.FEEDS.get(key, f"CN-UTC8-p{pages}"),
        key in DEMO,
        resume=resume,
    )
    try:
        for number in range(run.pages + 1, pages + 1):
            current = Source.objects.get(pk=key)
            if current.policy_version != run.version:
                raise PermissionError
            rows = fetch(current, number)
            if number == pages:
                commit(run, rows)
            else:
                apply_page(run, Page(rows, cursor=str(number + 1)))
    except Exception as exc:
        fail(run, exc)
        raise
    return run.count
