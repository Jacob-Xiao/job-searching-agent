"""Restricted, optional file import. Extract facts in memory. No advertisement text in the catalog."""

import hashlib
import io
import json
import re
from datetime import UTC, datetime, timedelta
from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .models import Posting

from .contracts import CITIES, SKILLS
from .himalayas import PublicHTTPS

HOST = "storage.stapply.ai"
TERMS = "https://www.stapply.ai/terms"
PROVIDERS = {
    "beisen": "北森",
    "wintalent": "网才",
    "ashby": "Ashby",
    "apple": "Apple",
    "amazon": "Amazon",
    "pingan": "平安",
    "jd": "京东",
    "bytedance": "字节跳动",
    "feishu_hire": "飞书招聘",
    "moka": "Moka",
    "smartrecruiters": "SmartRecruiters",
    "lever": "Lever",
    "google": "Google",
    "eightfold": "Eightfold",
}
# Reviewed local samples only. Routes for other files remain diagnostic.
ALL_FILES = {"stapply-" + name.replace("_", "-"): name for name in PROVIDERS}
FILES = {
    k: v
    for k, v in ALL_FILES.items()
    if v
    in (
        "google",
        "eightfold",
        "pingan",
        "feishu_hire",
        "lever",
        "bytedance",
        "apple",
        "ashby",
        "beisen",
        "smartrecruiters",
    )
}
ROUTES = {
    "google": r"www\.google\.com/about/careers/applications/jobs/results/\d+-[a-z0-9-]+",
    "eightfold": r"(?:(?:nvidia|infineon|bms|qualcomm)\.eightfold\.ai|portal\.careers\.hsbc\.com)/careers/job/\d+",
    "beisen": r"[a-z0-9-]+\.zhiye\.com/portal/detail\?jobAdId=[a-f0-9-]{36}",
    "wintalent": r"[a-z0-9-]+\.hotjob\.cn/SU[a-f0-9]{24}/mc/detail\?postId=[a-f0-9]{24}&recruitType=[12]",
    "ashby": r"jobs\.ashbyhq\.com/[\w.-]+/[a-f0-9-]{36}",
    "apple": r"jobs\.apple\.com/en-us/details/\d+/[a-z0-9-]+",
    "amazon": r"www\.amazon\.jobs/en/jobs/\d+/[a-z0-9-]+",
    "pingan": r"talent\.pingan\.com/recruit/position\.html\?positionId=[A-Fa-f0-9]{32}",
    "jd": r"zhaopin\.jd\.com/web/job/job_info_list/\d+#requirement-\d+",
    "bytedance": r"joinbytedance\.com/search/\d+",
    "feishu_hire": r"[a-z0-9-]+\.jobs\.feishu\.cn/[\w-]+/position/\d+/detail",
    "moka": r"(?:app|hire-r1)\.mokahr\.com/(?:campus|social)-recruitment/[\w-]+/\d+#/job/[a-f0-9-]{36}",
    "smartrecruiters": r"jobs\.smartrecruiters\.com/[\w.-]+/\d+[\w%().+-]*",
    "lever": r"jobs\.lever\.co/[\w.-]+/[a-f0-9-]{36}",
}
FIELDS = [
    "description",
    "url",
    "title",
    "company",
    "location",
    "country_iso",
    "workplace_type",
    "employment_type",
    "is_remote",
    "posted_at",
    "fetched_at",
    "application_deadline",
    "is_stale",
    "salary_min",
    "salary_max",
    "salary_currency",
    "salary_period",
]


def safe(source: str, link: str) -> bool:
    return (
        source in ALL_FILES
        and len(link) <= 590
        and bool(re.fullmatch("https://" + ROUTES[ALL_FILES[source]], link))
        and not re.search(r"\.\.|%(?:2f|5c|2e|0a|0d|25)", link, re.IGNORECASE)
    )


def requisition(link: str) -> str:
    # Only strip the title slug on this ATS. Keep the tenant, employer identity
    # and requisition number. The source-specific ID and redirect remain untouched.
    m = re.fullmatch(
        r"(https://jobs\.smartrecruiters\.com/[\w.-]+/\d{10,})(?:-[\w%().+-]*)?", link
    )
    canonical = m[1].lower() if m and safe("stapply-smartrecruiters", link) else link
    return hashlib.sha256(canonical.encode()).hexdigest()


def admitted(row: "Posting") -> bool:
    from .reviewed import CHECKED, FILE_HASHES, UNTIL

    name = FILES.get(row.source_id)
    if not name or not safe(row.source_id, row.link) or row.attribution_url != TERMS:
        return False
    # Reapply the evidence limit to already cached samples as well as new
    # writes. Never let an older default satisfy an on-site constraint.
    if name == "eightfold":
        variants = row.facts.get("variants", [])
        if any(v.get("mode") == "onsite" for v in variants):
            row.facts = {
                **row.facts,
                "variants": [
                    {**v, "mode": "unknown", "path": "location / 办公方式待确认"}
                    if v.get("mode") == "onsite"
                    else v
                    for v in variants
                ],
                "paths": {**row.facts.get("paths", {}), "mode": "默认现场标签未验证"},
            }
        from django.utils import timezone

        from .approvals import HYBRID_ROWS
        from .approvals import UNTIL as REVIEW_END

        key = hashlib.sha256(
            json.dumps([row.link, row.title, row.city], ensure_ascii=False).encode()
        ).hexdigest()
        if (
            row.link.startswith("https://portal.careers.hsbc.com/")
            and key in HYBRID_ROWS
            and timezone.now() < REVIEW_END
            and len(variants) == 1
            and row.facts["variants"][0].get("mode") == "unknown"
        ):
            row.facts = {
                **row.facts,
                "variants": [
                    {
                        **row.facts["variants"][0],
                        "mode": "hybrid",
                        "path": "原站 Hybrid Worker / location",
                    }
                ],
                "paths": {
                    **row.facts.get("paths", {}),
                    "mode": "HSBC 原站 Hybrid Worker · 2026-12-24",
                },
            }
    if name in ("google", "eightfold") and row.facts.get("experience"):
        from . import approvals

        months = approvals.ROLE_MONTHS.get(
            hashlib.sha256(row.link.encode()).hexdigest()
        )
        if (
            not months
            or datetime.now(UTC) >= approvals.UNTIL
            or row.facts["experience"]
            != [{"scope": "role_specific", "min_months": months}]
        ):
            paths = {
                k: v for k, v in row.facts.get("paths", {}).items() if k != "experience"
            }
            row.facts = {**row.facts, "experience": [], "paths": paths}
    if name not in FILE_HASHES:
        return True
    digest = hashlib.sha256(row.link.encode()).hexdigest()
    paths = row.facts.get("paths", {})
    return (
        digest in CHECKED
        and digest == row.external_id
        and row.valid_until <= UNTIL
        and isinstance(paths, dict)
        and paths.get("file") == FILE_HASHES[name]
        and (
            not (row.facts.get("profile") or {}).get("trusted")
            or CHECKED[digest] == row.company
        )
    )


def get(path: str, limit: int) -> bytes:
    conn = PublicHTTPS(HOST, timeout=20)
    try:
        conn.request(
            "GET",
            "/jobs/v1/" + path,
            headers={"User-Agent": "JSA/0.3 local data evaluation"},
        )
        r = conn.getresponse()
        if r.status != 200:
            raise ValueError(f"HTTP {r.status}")
        data = r.read(limit + 1)
        if len(data) > limit:
            raise ValueError("oversize")
        return data
    finally:
        conn.close()


def manifest() -> dict[str, Any]:
    result = json.loads(get("manifest.json", 800000))
    if not isinstance(result, dict) or not isinstance(result.get("by_ats"), dict):
        raise TypeError("invalid manifest")
    return result


def download(
    name: str, index: dict[str, Any]
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    if name not in PROVIDERS or name in index["stale_sources"]:
        raise ValueError("unapproved or stale")
    meta = index["by_ats"][name]
    size = meta["parquet_size_bytes"]
    path = name + "/jobs.parquet"
    if (
        meta["parquet"] != "https://" + HOST + "/jobs/v1/" + path
        or not 0 < size <= 215_000_000
    ):
        raise ValueError("file budget")
    body = get(path, size)
    digest = hashlib.sha256(body).hexdigest()
    if len(body) != size or digest != meta["parquet_sha256"]:
        raise ValueError("changed file")
    f = import_module("pyarrow.parquet").ParquetFile(io.BytesIO(body))
    if f.metadata.num_rows != meta["rows"] or not 0 < meta["rows"] <= 500000:
        raise ValueError("row budget")
    out = []
    for batch in f.iter_batches(columns=FIELDS, batch_size=8192):
        countries = batch.column("country_iso").to_pylist()
        if "CN" in countries:
            out.extend(
                batch.take(
                    [i for i, x in enumerate(countries) if x == "CN"]
                ).to_pylist()
            )
    return out, {
        "rows": meta["rows"],
        "sha256": digest,
        "bytes": size,
        "china": len(out),
        "manifest_updated": index["updated_at"],
    }


def stamp(x: Any) -> datetime | None:
    if x is None:
        return None
    date = datetime.fromisoformat(str(x))
    if not date.tzinfo:
        raise ValueError("no zone")
    return date.astimezone(UTC)


def select(name: str, r: dict[str, Any]) -> dict[str, Any] | None:
    from .ingestion import safe_label

    now = datetime.now(UTC)
    try:
        posted = stamp(r.get("posted_at"))
        fetched = stamp(r.get("fetched_at"))
        end = stamp(r.get("application_deadline"))
    except (ValueError, OverflowError):
        return None
    key = "stapply-" + name.replace("_", "-")
    title = r.get("title")
    link = r.get("url")
    if (
        r.get("country_iso") != "CN"
        or not fetched
        or not now - timedelta(hours=72) < fetched <= now
        or (end and end <= now)
        or (posted and not now - timedelta(days=90) < posted <= now)
        or r.get("is_stale") is not False
        or r.get("is_remote") is True
        or r.get("workplace_type") not in (None, "onsite", "hybrid")
        or not isinstance(link, str)
        or not safe(key, link)
        or not isinstance(title, str)
        or not safe_label(title, 200)
        or not safe_label(r.get("company"), 140)
        or re.search(r"远程|\bremote\b", title, re.IGNORECASE)
    ):
        return None
    loc = str(r.get("location") or "").strip()
    if name == "beisen":
        loc = re.sub(r"^广东省·(?=深圳|广州)|^浙江省·(?=杭州)", "", loc)
        loc = re.sub(r"市·[\u4e00-\u9fff]{1,8}区$", "市", loc)
    if name == "amazon":
        loc = loc.removesuffix(", CHN")
    loc = re.sub(
        r"^(Shenzhen|Guangzhou),\s*Guangdong(?: Province)?(?=,\s*(?:China|CN)$)|^(Hangzhou),\s*Zhejiang(?: Province)?(?=,\s*(?:China|CN)$)",
        r"\1\2",
        loc,
        flags=re.IGNORECASE,
    )
    cities = [
        v
        for k, v in CITIES.items()
        if re.fullmatch(
            rf"(?:[^,，]{{1,16}}区,\s*)?(?:{k}市?|{v[3:]})(?:,\s*(?:{k}市|{v[3:]}))?(?:,\s*(?:中国|CN|China|Chinese Mainland))?",
            loc,
            re.IGNORECASE,
        )
    ]
    if len(cities) != 1:
        return None
    from .disclosures import extract

    evidence = extract(r)
    if name == "eightfold" and evidence["mode"] == "onsite":
        evidence["mode"] = "unknown"
        evidence["proof"]["mode"] = "默认现场标签未验证"
    return {
        **evidence,
        "city": cities[0],
        "title": title,
        "company": r["company"],
        "url": link,
        "posted": posted,
        "fetched": fetched,
        "deadline": end,
        "employment": {
            "FULL_TIME": "full_time",
            "PART_TIME": "part_time",
            "INTERN": "intern",
            "CONTRACT": "contract",
        }.get(str(r.get("employment_type"))),
        "skills": [
            s
            for s in SKILLS
            if re.search(
                rf"(?<![a-z0-9]){re.escape(s)}(?![a-z0-9])", title, re.IGNORECASE
            )
        ],
    }


def choose(rows: list[dict[str, Any]], limit: int = 40) -> list[dict[str, Any]]:
    from collections import Counter

    count: Counter[str] = Counter()
    seen = set()
    result = []
    for r in sorted(
        rows,
        key=lambda r: (
            r["mode"] == "unknown",
            not r["posted"],
            -(r["posted"] or r["fetched"]).timestamp(),
            r["url"],
        ),
    ):
        if r["url"] in seen or count[r["city"]] >= limit:
            continue
        result.append(r)
        count[r["city"]] += 1
        seen.add(r["url"])
    return result
