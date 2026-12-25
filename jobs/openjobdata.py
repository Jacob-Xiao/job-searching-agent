"""Read the complete, pinned publisher release for the reviewed five-city projection."""

import hashlib
import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from django.utils import timezone

from .contracts import CITIES
from .models import Posting, Source
from .stapply import requisition, safe, stamp

KEY = "openjobdata-cn"
SCOPE = "active-v2:CN-five:smart-ashby-greenhouse:v1"
CREDIT = "https://huggingface.co/datasets/scholarweave/Jobs-Dataset-v2"
LICENSE = "https://www.apache.org/licenses/LICENSE-2.0"
EDITIONS = {
    "a41e64cc21721c31e07eca0f99ec29159d3f4238": "120e3ee69d25dd47c4579871cb99bc52746212d67ae397eb71c374b4e6f7816e",
    "0243ec7ce98b067a149ae9270e5bc74768803e5a": "c721b052f666a9c1c0a6c5695c7c52ecc321310844626eeb701618e6da4f25f3",
}


MEMBERS = {
    "a41e64cc21721c31e07eca0f99ec29159d3f4238": "42a806a307212f786d202cd706a250f3c7d34bd583f82c3b497cd585b4a5715f",
    "0243ec7ce98b067a149ae9270e5bc74768803e5a": "1bccc92cc5bbce90ab00821e09b089a69bb0f831fa298a5058b09269f7e44e61",
}


def link_for(link: str) -> str:
    if link.startswith("https://jobs.ashbyhq.com/"):
        link = link.removesuffix("/application")
        return link if safe("stapply-ashby", link) else ""
    if safe("stapply-smartrecruiters", link):
        return link
    if re.fullmatch(
        r"https://job-boards\.greenhouse\.io/[a-zA-Z0-9_-]+/jobs/\d+", link
    ):
        return link
    return ""


def checked(p: Posting) -> bool:
    paths = p.facts.get("paths", {})
    rev = paths.get("edition")
    return bool(
        p.attribution_url == CREDIT
        and rev in EDITIONS
        and p.link
        and link_for(p.link) == p.link
        and hashlib.sha256(p.link.encode()).hexdigest() == p.external_id
        and paths.get("file") == EDITIONS[rev]
    )


def evidence_key(link: str, title: str, city: str) -> str:
    return hashlib.sha256(
        json.dumps([link, title, city], ensure_ascii=False).encode()
    ).hexdigest()


def can_show(p: Posting) -> bool:
    from .approvals import OPEN_ROWS, UNTIL

    return (
        timezone.now() < UNTIL
        and checked(p)
        and (
            p.link.startswith("https://job-boards.greenhouse.io/")
            or evidence_key(p.link, p.title, p.city) in OPEN_ROWS
        )
    )


def project(src: Source, row: dict[str, Any], rev: str, at: datetime) -> Posting | None:
    from .ingestion import safe_label

    city = str(row["location_city"])
    loc = CITIES.get(city, "CN-" + city)
    link = link_for(row.get("apply_url") or "")
    title = row["title"]
    org = row["company"]
    posted = stamp(row["posted_at"])
    seen = stamp(row["last_seen_at"])
    deadline = stamp(row["deadline"])
    if (
        not link
        or loc not in CITIES.values()
        or row["country"] not in ("China", "CN", "中国")
        or row["location_country_code"] != "CN"
        or row["is_remote"] is not False
        or row["loc_remote"] is True
        or row["workplace_type"] not in ("onsite", "hybrid", "tbc", None)
        or not safe_label(org, 140)
        or not safe_label(title, 200)
        or re.search(r"\bremote\b|远程", title, re.IGNORECASE)
        or not seen
        or not at - timedelta(hours=48) < seen <= at
        or not posted
        or not at - timedelta(days=90) < posted <= at
        or (deadline and deadline <= at)
    ):
        return None
    now = timezone.now()
    end = min(src.expires_at, seen + timedelta(hours=72), deadline or src.expires_at)
    if end <= now:
        return None
    paths = {
        "entry": "apply_url",
        "role": "title",
        "company": "companies.name / company_id",
        "file": EDITIONS[rev],
        "edition": rev,
        "date": "posted_at",
        "observed": seen.isoformat(),
        "employment": "employment_type",
    }
    mode = "hybrid" if row["workplace_type"] == "hybrid" else "unknown"
    if mode != "unknown":
        paths["mode"] = "workplace_type"
    pay = None
    experience: list[dict[str, Any]] = []
    from .approvals import DESIGN, PARTNERSHIP, UNTIL

    key = evidence_key(link, title, loc)
    end = min(end, UNTIL)
    if key == PARTNERSHIP and (
        row["salary_currency"],
        row["salary_frequency"],
        row["salary_min"],
        row["salary_max"],
    ) == ("CNY", "monthly", 35500, 80000):
        pay = {
            "low": 35500,
            "high": 80000,
            "basis": "unknown",
            "currency": "CNY",
            "period": "month",
        }
        paths["salary"] = "compensation / 原站 CN¥35.5K–80K per month"
    if key == DESIGN and row.get("experience") == [
        {"scope": "role_specific", "min_months": 60}
    ]:
        experience = row["experience"]
        paths["experience"] = "description_plain / 原站 Design & Technology 专项"
    identity = hashlib.sha256(link.encode()).hexdigest()
    facts = {
        "entity": hashlib.sha256(org.casefold().strip().encode()).hexdigest(),
        "requisition": requisition(link),
        "posted_at": posted.isoformat(),
        "employment": {
            "fulltime": "full_time",
            "parttime": "part_time",
            "internship": "intern",
            "contract": "contract",
        }.get(re.sub("[ -]", "", str(row["employment_type"]).lower())),
        "variants": [
            {
                "city": loc,
                "mode": mode,
                "salary": pay,
                "path": "job_model_json.location / workplace_type",
            }
        ],
        "experience": experience,
        "parser": "m5.2",
        "paths": paths,
    }
    return Posting(
        source=src,
        version=src.policy_version,
        external_id=identity,
        link=link,
        company=org,
        title=title,
        city=loc,
        remote=False,
        skills=[],
        checked_at=now,
        deadline=deadline,
        valid_until=end,
        attribution_url=CREDIT,
        facts=facts,
    )


def read_edition(src: Source, rev: str) -> tuple[list[Posting], dict[str, Any]]:
    if rev not in EDITIONS:
        raise ValueError("unreviewed edition")
    path = Path(".local/m5-ojd-full") / rev / "projection.json"
    with path.open("rb") as file:
        raw = file.read(8000001)
    if len(raw) > 8000000 or hashlib.sha256(raw).hexdigest() != EDITIONS[rev]:
        raise ValueError("projection mismatch")
    data = json.loads(raw)
    meta = data["version"]
    at = datetime.fromisoformat(meta["at"])
    if (
        meta["rev"] != rev
        or meta["shards"] != 64
        or meta["cn"] != len(data["facts"])
        or not timezone.now() - timedelta(hours=72) < at <= timezone.now()
    ):
        raise ValueError("stale or incomplete edition")
    eligible = [p for x in data["facts"] if (p := project(src, x, rev, at))]
    if not eligible or len({p.external_id for p in eligible}) != len(eligible):
        raise ValueError("empty or repeated posting")
    return eligible, dict(meta)
