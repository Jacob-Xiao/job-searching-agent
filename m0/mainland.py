"""Bounded anonymous diagnostics. No job titles, identifiers or body in the report."""

import argparse
import csv
import datetime as dt
import hashlib
import json
import re
import time
from collections import Counter
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from jobs.mainland import BOARDS

ROOT = Path(__file__).parent
CITIES = {"BJ": "Beijing", "SH": "Shanghai"}


def local_city(loc: dict[str, Any]) -> str:
    if str(loc.get("country", "")).lower() != "cn" or loc.get("remote") is not False:
        return ""
    for key, cn in (("BJ", "北京"), ("SH", "上海")):
        if re.search(CITIES[key] + "|" + cn, str(loc.get("city", "")), re.IGNORECASE):
            return key
    return ""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


def measure() -> dict[str, Any]:
    with (ROOT / "queries.csv").open(encoding="utf-8-sig") as f:
        questions = [q for q in csv.DictReader(f) if q["region"] in CITIES]
    hits = Counter({q["id"]: 0 for q in questions})
    tests = []
    for slug in BOARDS:
        for area in ("CN", "BJ", "SH"):
            base = f"https://api.smartrecruiters.com/v1/companies/{slug}/postings?country=cn"
            url = base + (
                "&limit=5" if area == "CN" else "&city=" + CITIES[area] + "&limit=100"
            )
            meta: dict[str, Any] = {
                "board": slug,
                "area": area,
                "url": url,
                "utc": dt.datetime.now(dt.UTC).isoformat(),
            }
            tests.append(meta)
            try:
                with build_opener(NoRedirect()).open(
                    Request(
                        url,
                        headers={"User-Agent": "JSA/0.2 public listing diagnostics"},
                    ),
                    timeout=10,
                ) as reply:
                    data = reply.read(3000001)
                    meta.update(status=reply.status, age=reply.headers.get("Age"))
                    if (
                        len(data) > 3000000
                        or reply.headers.get_content_type() != "application/json"
                    ):
                        raise ValueError("format")
                obj = json.loads(data)
                rows = obj["content"]
                if not isinstance(rows, list):
                    raise TypeError("schema")
                unique = {str(r["id"]): r for r in rows if r.get("id")}
                local = (
                    [
                        r
                        for r in unique.values()
                        if local_city(r.get("location") or {}) == area
                    ]
                    if area != "CN"
                    else []
                )
                counts: Counter[str] = Counter()
                for row in local:
                    for q in questions:
                        if q["region"] == area and re.search(
                            q["pattern"], row.get("name") or "", re.IGNORECASE
                        ):
                            counts[q["id"]] += 1
                hits.update(counts)
                meta.update(
                    total=obj["totalFound"],
                    returned=len(rows),
                    distinct=len(unique),
                    local=len(local),
                    cn=sum(
                        str((r.get("location") or {}).get("country")).lower() == "cn"
                        for r in unique.values()
                    ),
                    title=sum(bool(r.get("name")) for r in local),
                    ref=sum(bool(r.get("refNumber")) for r in local),
                    released=sum(bool(r.get("releasedDate")) for r in local),
                    department=sum(
                        bool((r.get("department") or {}).get("label")) for r in local
                    ),
                    salary=sum(
                        bool(r.get("salary") or r.get("salaryRange")) for r in local
                    ),
                    id_digest=hashlib.sha256(
                        json.dumps(sorted(unique)).encode()
                    ).hexdigest(),
                    hits=dict(counts),
                )
            except HTTPError as exc:
                meta["status"] = exc.code
                exc.close()
                if exc.code in (401, 403, 429):
                    return {"requests": tests, "hits": dict(hits), "stopped": True}
            except (
                URLError,
                OSError,
                ValueError,
                KeyError,
                TypeError,
                AttributeError,
            ) as exc:
                meta["error"] = type(exc).__name__
            time.sleep(1.6)
    return {"requests": tests, "hits": dict(hits), "stopped": False}


def read(url: str) -> dict[str, Any]:
    time.sleep(1.5)
    with build_opener(NoRedirect()).open(
        Request(url, headers={"User-Agent": "JSA/0.2 public listing diagnostics"}),
        timeout=10,
    ) as res:
        data = res.read(3000001)
        if len(data) > 3000000 or res.headers.get_content_type() != "application/json":
            raise ValueError("shape")
        result = json.loads(data)
        if not isinstance(result, dict):
            raise TypeError("shape")
        return result


def audit(baseline_path: Path) -> dict[str, Any]:
    data: dict[str, Any] = {"utc": dt.datetime.now(dt.UTC).isoformat(), "boards": {}}
    baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
    for slug in BOARDS:
        base = f"https://api.smartrecruiters.com/v1/companies/{slug}/postings"
        records: dict[str, str] = {}
        metrics: Counter[str] = Counter()
        data["boards"][slug] = metrics
        for area, city in CITIES.items():
            r = read(base + "?country=cn&city=" + city + "&limit=100")
            rows = {str(x["id"]): x for x in r["content"] if x.get("id")}
            old = next(
                x
                for x in baseline["requests"]
                if x["board"] == slug and x["area"] == area
            )
            metrics["identical_pages"] += int(
                hashlib.sha256(json.dumps(sorted(rows)).encode()).hexdigest()
                == old.get("id_digest")
            )
            for k, x in rows.items():
                if (
                    re.fullmatch(r"[0-9]{5,25}", k)
                    and local_city(x.get("location") or {}) == area
                ):
                    records[k] = area
        metrics["pool"] = len(records)
        for key in sorted(records, key=lambda k: hashlib.sha256(k.encode()).digest())[
            :10
        ]:
            metrics["sample"] += 1
            try:
                job = read(base + "/" + key)
            except HTTPError as exc:
                metrics[str(exc.code)] += 1
                exc.close()
                if exc.code in (401, 403, 429):
                    data["stopped"] = True
                    return data
                continue
            except (URLError, OSError, ValueError):
                metrics["failed"] += 1
                continue
            metrics["same_id_city"] += int(
                str(job.get("id")) == key
                and local_city(job.get("location") or {}) == records[key]
            )
            metrics["salary"] += int(bool(job.get("salary") or job.get("salaryRange")))
            metrics["sections"] += int(bool((job.get("jobAd") or {}).get("sections")))
            metrics["apply_https"] += int(
                urlsplit(job.get("applyUrl") or "").scheme == "https"
            )
            metrics["posting_https"] += int(
                urlsplit(job.get("postingUrl") or "").scheme == "https"
            )
    data["finished"] = dt.datetime.now(dt.UTC).isoformat()
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--details-of", type=Path)
    args = parser.parse_args()
    if args.out.exists() or args.out.suffix != ".json":
        parser.error("Use a new .json output")
    report = audit(args.details_of) if args.details_of else measure()
    with args.out.open("x", encoding="utf-8", newline="\n") as out:
        json.dump(report, out, ensure_ascii=False, indent=2)
        out.write("\n")
    print(report.get("hits", report.get("boards")))
