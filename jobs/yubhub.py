"""Data by YubHub (https://yubhub.co). Structured facts only, no employer copy."""

import hashlib
import json
import re
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

from django.utils import timezone

from .himalayas import PublicHTTPS
from .models import Posting, Source

CREDIT = "Data by YubHub (https://yubhub.co)"
RIGHTS = 'Free to redistribute with attribution: "' + CREDIT + '"'
CITIES = {
    "beijing": "北京",
    "shanghai": "上海",
    "hangzhou": "杭州",
    "shenzhen": "深圳",
    "guangzhou": "广州",
}
FEEDS = {"yubhub-" + slug: slug for slug in CITIES}
LINKS = {
    "portal.careers.hsbc.com": r"/careers/job/\d+",
    "job-boards.greenhouse.io": r"/[\w.-]+/jobs/\d+",
    "boards.greenhouse.io": r"/[\w.-]+/jobs/\d+",
    "jobs.smartrecruiters.com": r"/[\w.-]+/\d+[^/]*",
    "jobs.ashbyhq.com": r"/[\w.-]+/[a-f0-9-]{32,36}",
    "apply.workable.com": r"/[\w.-]+/j/[\w-]+/?",
    "jobs.workable.com": r"/view/[A-Za-z0-9]+/[^/]+",
    "jobs.lever.co": r"/[\w.-]+/[0-9a-f-]{32,36}",
}
HOST = "feeds.yubhub.co"


def safe_apply(value: object) -> bool:
    if (
        not isinstance(value, str)
        or not value.startswith("https://")
        or len(value) > 590
        or re.search(r"[\s\\?#\x00-\x1f]", value)
    ):
        return False
    try:
        parts = urlsplit(value)
    except ValueError:
        return False
    if not re.fullmatch(r"/[\w./()~%+-]+", parts.path) or re.search(
        r"\.\.|%(?:2f|5c|2e|0a|0d|25)", parts.path, re.IGNORECASE
    ):
        return False
    if re.fullmatch(r"[a-z0-9-]+\.wd\d+\.myworkdayjobs\.com", parts.netloc):
        return bool(re.fullmatch(r"/(?:[a-zA-Z-]+/)?[\w.-]+/job/.+", parts.path))
    return parts.netloc in LINKS and bool(re.fullmatch(LINKS[parts.netloc], parts.path))


def legal(feed: dict[str, Any], city: str) -> bool:
    facet = feed.get("x-facet") or {}
    return (
        city in CITIES
        and feed.get("x-rights") == RIGHTS
        and isinstance(facet, dict)
        and facet.get("type") == "city"
        and facet.get("slug") == city
        and isinstance(feed.get("jobs"), list)
        and all(isinstance(item, dict) for item in feed["jobs"])
        and type(facet.get("count")) is int
        and len(feed["jobs"]) == facet.get("count")
        and 0 < len(feed["jobs"]) <= 100
    )


def read_feed(city: str) -> dict[str, Any]:
    if city not in CITIES:
        raise ValueError("unsupported city")
    conn = PublicHTTPS(HOST, timeout=8)
    try:
        conn.request(
            "GET",
            f"/facet/city/{city}.json",
            headers={"User-Agent": "JSA/0.2 local search preview"},
        )
        res = conn.getresponse()
        if res.status in (401, 403):
            raise PermissionError
        if res.status != 200 or res.headers.get_content_type() != "application/json":
            raise ValueError(f"HTTP {res.status}")
        data = res.read(2_000_001)
        if len(data) > 2_000_000:
            raise ValueError("size")
        obj = json.loads(data)
        if not isinstance(obj, dict):
            raise TypeError("shape")
        return obj
    finally:
        conn.close()


def accepted(job: dict[str, Any], city: str) -> bool:
    location = job.get("jobLocation")
    if not isinstance(location, dict) or not isinstance(location.get("address"), dict):
        return False
    address = location["address"]
    return (
        address.get("addressCountry") == "CN"
        and str(address.get("addressLocality")).casefold() == city
        and job.get("x-work-arrangement") in (None, "hybrid", "onsite")
        # The reviewed city feed does not define expiry semantics. Do not
        # silently cache a newly supplied deadline past its validity.
        and job.get("validThrough") is None
        and job.get("isListed") is not False
        and job.get("isClosed") is not True
        and safe_apply(job.get("url"))
        and job["url"] == job.get("x-apply-url")
    )


def normalize(source: Source, feed: dict[str, Any]) -> list[Posting]:
    from .ingestion import safe_label

    city = FEEDS[source.key]
    if not legal(feed, city):
        raise ValueError("unapproved feed shape")
    from .sources import allowed
    from .stapply import admitted, requisition

    now = timezone.now()
    rows = []
    # Only align exact, currently admitted requisitions on the employer-owned portal.
    branch = {}
    if any(
        str(x.get("url", "")).startswith("https://portal.careers.hsbc.com/")
        for x in feed["jobs"]
    ):
        for p in Posting.objects.select_related("source").filter(
            source_id="stapply-eightfold",
            company="HSBC",
            status="open",
            city="CN-" + city.title(),
            valid_until__gt=now,
            separate=False,
            link__startswith="https://portal.careers.hsbc.com/",
        ):
            if (
                allowed(p.source, "read")
                and p.version == p.source.policy_version
                and admitted(p)
            ):
                branch[p.link, p.title.casefold()] = p.facts["entity"]

    for item in feed["jobs"]:
        if not accepted(item, city):
            continue
        identifier = item.get("identifier")
        company = item.get("hiringOrganization")
        if not isinstance(identifier, dict) or not isinstance(company, dict):
            continue
        key = identifier.get("value")
        org = company.get("name")
        title = item.get("title")
        if not (
            isinstance(key, str)
            and re.fullmatch(r"job_[a-z0-9-]{3,70}", key)
            and isinstance(org, str)
            and safe_label(org, 140)
            and safe_label(title, 200)
        ):
            continue
        link = item["url"]
        skills = item.get("x-skills-required")
        mode = item.get("x-work-arrangement") or "unknown"
        location = "CN-" + city.title()
        try:
            publication = datetime.fromisoformat(str(item.get("datePosted")))
            published = (
                publication.isoformat()
                if publication.tzinfo and publication <= now
                else None
            )
        except ValueError:
            published = None
        facts = {
            "posted_at": published,
            "parser": "m3.1",
            "entity": branch.get(
                (link, title.casefold()),
                hashlib.sha256(org.casefold().strip().encode()).hexdigest(),
            ),
            "requisition": requisition(link),
            "variants": [
                {
                    "city": location,
                    "mode": mode,
                    "path": "jobLocation.address / x-work-arrangement",
                }
            ],
            "paths": {
                "skills": "x-skills-required",
                "date": "datePosted",
                "company": "hiringOrganization.name",
                "role": "title",
                "entry": "x-apply-url",
            },
        }
        if (link, title.casefold()) in branch:
            facts["paths"]["identity"] = (
                "HSBC · 同一申请编号、标题、城市 / 保留原发布名"
            )
        rows.append(
            Posting(
                source=source,
                version=source.policy_version,
                external_id=key,
                title=title,
                company=org,
                city=location,
                remote=False,
                skills=[s for s in skills if safe_label(s, 70)][:30]
                if isinstance(skills, list)
                else [],
                link=link,
                attribution_url="https://yubhub.co/",
                facts=facts,
                checked_at=now,
                valid_until=min(source.expires_at, now + timedelta(hours=2)),
            )
        )
    return rows
