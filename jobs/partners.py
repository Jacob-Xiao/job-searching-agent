"""One approved page / revision per publisher. No automatic discovery or crawling."""

import csv
import hashlib
import io
import ipaddress
import json
import re
import socket
import ssl
from datetime import datetime, timedelta
from http.client import HTTPSConnection
from typing import Any

from django.utils import timezone

from . import openjobdata
from .approvals import APPROVED, UNTIL
from .models import Posting, Source
from .stapply import requisition, safe, stamp

SWEEP = "jobsweep-cn"
FILES = {
    "cleanfeeds-cn": (
        "cleanfeeds/tech-jobs-daily",
        "adfdf098d835c15ee2ba9160bdeb88e594640ab5",
        "data/jobs-2026-12-24.csv",
        "993142893d45738c2ec22788d0ed5837ac6a0211620850fde4ba05ef688564e3",
    ),
    "storesignal-cn": (
        "storesignalhq/fresh-jobs-sample",
        "bb5cbd373613c3d93db005a3d6150bacd2c7bc39",
        "jobs.csv",
        "8debebf0dbbec30698864b6706cded211d3c896591c172d54a57636d29d4c1ee",
    ),
}
BASE = "https://huggingface.co/datasets/"
PARTNERS = {
    openjobdata.KEY: ("OpenJobData · Scholarweave", openjobdata.CREDIT),
    SWEEP: ("JobSweep", "https://jobsweep.works/terms"),
    "cleanfeeds-cn": ("CleanFeeds", BASE + FILES["cleanfeeds-cn"][0]),
    "storesignal-cn": (
        "StoreSignal fresh jobs sample",
        BASE + FILES["storesignal-cn"][0],
    ),
}


def read(key: str) -> bytes:
    if key == SWEEP:
        host = "jobsweep.works"
        path = "/api/v1/jobs?location=Shanghai&has_salary=true&limit=25"
    else:
        host = "huggingface.co"
        repo, rev, name, _ = FILES[key]
        path = f"/datasets/{repo}/raw/{rev}/{name}"
    conn = HTTPSConnection(host, timeout=12)
    try:
        addr = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)[0][4][0]
        ip = ipaddress.ip_address(addr)
        if not ip.is_global or ip.is_multicast:
            raise ValueError("non-public address")
        with socket.create_connection((str(ip), 443), timeout=12) as sock:
            conn.sock = ssl.create_default_context().wrap_socket(
                sock, server_hostname=host
            )
            conn.request(
                "GET",
                path,
                headers={"User-Agent": "JSA/0.5 local job search validation"},
            )
            res = conn.getresponse()
            if (
                res.status != 200
                or int(res.getheader("Age") or 0) > 3600
                and key == SWEEP
            ):
                raise ValueError("invalid response")
            data = res.read(2000001)
            if len(data) > 2000000:
                raise ValueError("byte budget")
            return data
    finally:
        conn.close()


def signature(values: list[str]) -> str:
    return hashlib.sha256(json.dumps(values, ensure_ascii=False).encode()).hexdigest()


def attach_filing(p: Posting) -> None:
    # Attach a separately dated company fact without refreshing the source observation.
    from . import approvals

    if (
        p.source_id != "stapply-feishu-hire"
        or timezone.now() >= UNTIL
        or p.facts.get("profile")
    ):
        return
    if p.company == "影石创新科技股份有限公司":
        host, verified, n, ref = (
            "arashivision",
            approvals.FILING_ROWS,
            2856,
            "2026-04-29/1225235141.PDF#page=69",
        )
    elif p.company == "博士眼镜连锁股份有限公司":
        host, verified, n, ref = (
            "doctor-glasses",
            approvals.GLASSES_ROWS,
            952,
            "2026-04-28/1225198975.PDF#page=56",
        )
    else:
        return
    if (
        not p.link.startswith("https://" + host + ".jobs.feishu.cn/")
        or signature([p.link, p.title, p.city]) not in verified
    ):
        return
    entity = hashlib.sha256(p.company.encode()).hexdigest()
    if p.facts.get("entity") != entity:
        return
    profile = {
        "low": n,
        "high": n,
        "as_of": "2025-12-31",
        "trusted": True,
        "entity": entity,
        "reference": ref,
    }
    paths = {
        **p.facts.get("paths", {}),
        "profile": "招聘主体 · 2025 年报母公司在职人数 · " + ref,
    }
    p.facts = {**p.facts, "profile": profile, "paths": paths}


def reviewed(p: Posting) -> bool:
    key = p.source_id
    if key == openjobdata.KEY:
        return openjobdata.checked(p)
    digest = hashlib.sha256(p.link.encode()).hexdigest()
    if (
        key not in APPROVED
        or p.external_id != digest
        or p.valid_until > UNTIL
        or p.attribution_url
        != ("https://jobsweep.works/" if key == SWEEP else PARTNERS[key][1])
        or not safe(
            "stapply-lever" if key == "cleanfeeds-cn" else "stapply-smartrecruiters",
            p.link,
        )
    ):
        return False
    vals = [p.link, p.title, p.city]
    if key == SWEEP:
        vs = p.facts.get("variants", [])
        pay = vs[0].get("salary") if len(vs) == 1 else None
        if (
            not pay
            or pay.get("currency") != "CNY"
            or pay.get("basis") != "unknown"
            or p.city != "CN-Shanghai"
            or vs[0].get("city") != p.city
        ):
            return False
        vals = [
            p.link,
            p.title,
            p.company,
            str(pay.get("low")),
            str(pay.get("high")),
            pay.get("period"),
        ]
    elif p.facts.get("paths", {}).get("file") != FILES[key][3]:
        return False
    return signature(vals) in APPROVED[key]


def normalize(source: Source, row: dict[str, Any], now: datetime) -> Posting | None:
    from .ingestion import safe_label

    key = source.key
    sweep = key == SWEEP
    link = row.get("apply_url" if sweep else "url")
    title = row.get("title")
    company = row.get("company")
    if not (
        isinstance(link, str)
        and isinstance(title, str)
        and isinstance(company, str)
        and safe_label(title, 200)
        and safe_label(company, 140)
        and not re.search(r"\bremote\b|远程", title, re.IGNORECASE)
    ):
        return None
    posted = stamp(row.get("posted_at") or row.get("postedAt") or None)
    if not posted or not now - timedelta(days=90) < posted <= now:
        return None
    paths = {
        "entry": "url",
        "company": "company",
        "role": "title",
        "review": "原站标题、工作地及申请入口 · 2026-12-24",
        "date": "postedAt" if key == "storesignal-cn" else "posted_at",
    }
    pay = None
    if sweep:
        locs = row.get("locations")
        amounts = [row.get("salary_min"), row.get("salary_max")]
        if (
            row.get("location_count") != 1
            or not isinstance(locs, list)
            or len(locs) != 1
            or not isinstance(locs[0], dict)
            or locs[0].get("country") != "CN"
            or locs[0].get("city") != "Shanghai"
            or row.get("remote") != "onsite"
            or row.get("status") != "active"
            or row.get("closed_at")
            or row.get("salary_currency") != "CNY"
            or row.get("salary_period") not in ("month", "year")
            or not all(
                isinstance(n, str) and re.fullmatch(r"[1-9]\d{0,7}", n) for n in amounts
            )
        ):
            return None
        lo, hi = int(row["salary_min"]), int(row["salary_max"])
        if hi < lo:
            return None
        city = "CN-Shanghai"
        pay = {
            "currency": "CNY",
            "basis": "unknown",
            "period": row["salary_period"],
            "low": lo,
            "high": hi,
        }
        paths.update(
            entry="apply_url",
            salary="salary_min/max · currency/period · 原站金额及周期复核",
        )
    else:
        if key == "storesignal-cn" and (
            row.get("country") != "CN" or row.get("remote") != "false"
        ):
            return None
        found = re.fullmatch(
            r"(?:China - )?(Shanghai|Beijing|Shenzhen|Guangzhou|Hangzhou)(?:, (?:Shanghai|Shanghai Shi|Guangdong(?: Province| Sheng)?|Zhejiang)?, China)?",
            row["location"],
        )
        if not found:
            return None
        city = "CN-" + found[1]
        paths["file"] = FILES[key][3]
    digest = hashlib.sha256(link.encode()).hexdigest()
    # A negative remote flag or a distributor default doesn't establish on-site work.
    facts = {
        "entity": hashlib.sha256(company.casefold().strip().encode()).hexdigest(),
        "requisition": requisition(link),
        "posted_at": posted.isoformat(),
        "variants": [
            {
                "city": city,
                "mode": "unknown",
                "path": "locations[0]" if sweep else "location",
                "salary": pay,
            }
        ],
        "paths": paths,
        "parser": "m5.1",
    }
    item = Posting(
        source=source,
        version=source.policy_version,
        external_id=digest,
        title=title,
        company=company,
        city=city,
        remote=False,
        skills=[],
        link=link,
        facts=facts,
        attribution_url="https://jobsweep.works/" if sweep else PARTNERS[key][1],
        checked_at=now,
        valid_until=min(UNTIL, source.expires_at, now + timedelta(days=1)),
    )
    return item if reviewed(item) else None


def fetch(source: Source) -> list[Posting]:
    if source.key == openjobdata.KEY:
        raise ValueError("use import_openjobdata")
    if timezone.now() >= UNTIL:
        raise ValueError("reviews expired")
    key = source.key
    data = read(key)
    if key == SWEEP:
        page = json.loads(data)
        if not isinstance(page, dict):
            raise ValueError("wrong response")
        entries = page["items"]
        if (
            page.get("complete") is not True
            or not isinstance(entries, list)
            or len(entries) > 25
            or not all(isinstance(e, dict) for e in entries)
        ):
            raise ValueError("incomplete page")
    else:
        if hashlib.sha256(data).hexdigest() != FILES[key][3]:
            raise ValueError("snapshot changed")
        entries = list(csv.DictReader(io.StringIO(data.decode("utf-8-sig"))))
    now = timezone.now()
    result = [p for row in entries if (p := normalize(source, row, now))]
    if not result or len({x.external_id for x in result}) != len(result):
        raise ValueError("no verified unique rows")
    return result
