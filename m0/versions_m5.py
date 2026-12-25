"""Compare immutable public editions without retaining job text or downloaded files."""

import csv
import gzip
import hashlib
import io
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.request import urlopen

VERSIONS = {
    "cleanfeeds/tech-jobs-daily": [
        (
            "2026-12-23",
            "f6643a4c83e816361c49a12f693b359d86361a58",
            "97e5e5eeff72a98efbb6eea8eb1027e287d1d273432024c1a399a7db72c623a4",
        ),
        (
            "2026-12-24",
            "adfdf098d835c15ee2ba9160bdeb88e594640ab5",
            "993142893d45738c2ec22788d0ed5837ac6a0211620850fde4ba05ef688564e3",
        ),
    ],
    "storesignalhq/fresh-jobs-sample": [
        (
            "2026-12-23",
            "061005e77246fb744cded3b46c96f99b68fa829c",
            "2ccdbf531543477c2338229a7682fccce5a79eedba7542c8883535f49acdb54a",
        ),
        (
            "2026-12-24",
            "bb5cbd373613c3d93db005a3d6150bacd2c7bc39",
            "8debebf0dbbec30698864b6706cded211d3c896591c172d54a57636d29d4c1ee",
        ),
    ],
    "ltrix/jobsweep-weekly-new-jobs": [
        (
            "2026-12-16",
            "3e80bd98a56220dcb3beca729f43de401fe6426b",
            "934d25cd404dfceda8cea6bc29b4b5c6db9613f43ebd3f0c426a82df87b8b7f0",
        ),
        (
            "2026-12-21",
            "3e80bd98a56220dcb3beca729f43de401fe6426b",
            "fe44871ed379de828f9850fa6e51605157fd3ef4bf32e133b5dab320407400ae",
        ),
    ],
}
CITIES = re.compile(
    r"上海|北京|深圳|广州|杭州|\b(?:Beijing|Shanghai|Hangzhou|Shenzhen|Guangzhou)\b",
    re.IGNORECASE,
)


def download(repo: str, rev: str, name: str, digest: str, size: int) -> bytes:
    route = "resolve" if name.endswith(".gz") else "raw"
    with urlopen(
        f"https://huggingface.co/datasets/{repo}/{route}/{rev}/{name}", timeout=60
    ) as r:
        data = r.read(size + 1)
    if len(data) > size or hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("wrong dataset version")
    return data


def records(repo: str, date: str, rev: str, digest: str) -> csv.DictReader[str]:
    week = repo.startswith("ltrix/")
    path = (
        "jobs.csv"
        if repo.startswith("storesignal")
        else f"data/jobs-{date}.csv" + (".gz" if week else "")
    )
    data = io.BytesIO(download(repo, rev, path, digest, 16000000))
    return csv.DictReader(
        io.TextIOWrapper(
            gzip.GzipFile(fileobj=data) if week else data, encoding="utf-8-sig"
        )
    )


def main() -> None:
    result: dict[str, Any] = {}
    for repo, editions in VERSIONS.items():
        prev: dict[str, dict[str, str]] = {}
        for date, rev, digest in editions:
            total = 0
            current = {}
            for r in records(repo, date, rev, digest):
                total += 1
                if CITIES.search(r["location"]):
                    current[r.get("job_id") or r["url"]] = r
            result.setdefault(repo, []).append(
                {
                    "date": date,
                    "revision": rev,
                    "sha256": digest,
                    "rows": total,
                    "keys_with_city_text": len(current),
                    "companies": len({x["company"] for x in current.values()}),
                    "explicit_mode": sum(
                        x.get("work_mode") in ("onsite", "hybrid", "remote")
                        for x in current.values()
                    ),
                    "added": len(current.keys() - prev.keys()) if prev else None,
                    "missing": len(prev.keys() - current.keys()) if prev else None,
                    "retained": len(current.keys() & prev.keys()) if prev else None,
                    "changed": sum(
                        current[k] != prev[k] for k in current.keys() & prev.keys()
                    )
                    if prev
                    else None,
                }
            )
            prev = current
    out = {
        "observed": datetime.now(UTC).isoformat(),
        "credit": "JobSweep https://jobsweep.works/ · CleanFeeds · StoreSignal fresh jobs sample · CC BY 4.0 · filtered and counted. https://huggingface.co/datasets/{repo}",
        "results": result,
    }
    with Path("m0/versions_m5.json").open("x", encoding="utf-8") as fh:
        json.dump(out, fh, indent=2, ensure_ascii=False)


if __name__ == "__main__":
    main()
