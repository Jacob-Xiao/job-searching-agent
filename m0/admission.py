"""One bounded, read-only verification. Run from project root with python -m m0.admission."""

import argparse
import datetime as dt
import hashlib
import json
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from jobs.himalayas import (
    HOST,
    SCOPE,
    eligible,
    page,
    permitted_url,
    request,
    valid_pair,
)


def verify() -> dict[str, Any]:
    evidence: dict[str, Any] = {
        "started": dt.datetime.now(dt.UTC).isoformat(),
        "scope": "https://" + HOST + SCOPE,
        "pages": [],
    }
    unique: dict[str, dict[str, Any]] = {}
    for n in (1, 2):
        rows, meta = page(n)
        keys = [str(row.get("guid", "")) for row in rows]
        meta.update(
            page=n,
            rows=len(rows),
            eligible=sum(map(eligible, rows)),
            overlap=sum(key in unique for key in keys),
            ids_sha256=hashlib.sha256(json.dumps(sorted(keys)).encode()).hexdigest(),
        )
        evidence["pages"].append(meta)
        unique.update(zip(keys, rows))
        if not rows:
            break
        time.sleep(2)
    checked: list[dict[str, Any]] = []
    for key in sorted(unique, key=lambda k: hashlib.sha256(k.encode()).digest())[:10]:
        if not permitted_url(key):
            checked.append({"state": "off_scope"})
            continue
        time.sleep(2)
        try:
            response, info = request("/jobs/api" + urlsplit(key).path)
        except ValueError as err:
            if str(err) != "HTTP 410":
                raise
            checked.append({"state": "closed"})
            continue
        job = response.get("job") or {}
        info.update(
            identity=job.get("guid") == key,
            country_timezone=eligible(job),
            route=valid_pair(key, job.get("applicationLink")),
            unchanged=job.get("applicationLink") == unique[key].get("applicationLink"),
            unexpired=(job.get("expiryDate") or 0) > time.time(),
        )
        info["state"] = (
            "verified"
            if all(
                info[x]
                for x in (
                    "identity",
                    "country_timezone",
                    "route",
                    "unchanged",
                    "unexpired",
                )
            )
            else "unknown"
        )
        checked.append(info)
    evidence.update(
        unique=len(unique),
        eligible=sum(map(eligible, unique.values())),
        safe_links=sum(
            valid_pair(x.get("guid"), x.get("applicationLink")) for x in unique.values()
        ),
        lower_bound=sum(
            bool(x.get("minSalary") and x.get("currency") and x.get("salaryPeriod"))
            for x in unique.values()
        ),
        details=checked,
        verified=sum(x["state"] == "verified" for x in checked),
        complete_snapshot=False,
        finished=dt.datetime.now(dt.UTC).isoformat(),
    )
    return evidence


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.out.exists() or args.out.suffix != ".json":
        parser.error("Use a new JSON file")
    report = verify()
    with args.out.open("x", encoding="utf-8", newline="\n") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print({k: v for k, v in report.items() if k != "details"})
