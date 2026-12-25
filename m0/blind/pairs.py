"""Hold out distributor pairs by requisition. No employer data is persisted."""

import csv
import hashlib
import io
import json
import os
import re
import time
from collections import defaultdict
from datetime import UTC, datetime
from importlib import import_module
from pathlib import Path
from typing import NamedTuple
from urllib.request import urlopen

import django

REVISIONS = {
    "2026-12-22": "bb8287e1800b0492036273e021ac804e01047cce",
    "2026-12-21": "6e0f0966b85bfd7f8ea0a0093d0be9e403f47a59",
    "2026-12-20": "8d819b786fd4f7d1f4ce03b02bdcb75cde07846c",
    "2026-12-19": "03f0c73752010e78edec180fb94285619e208a94",
    "2026-12-18": "6167c6d0c4ea46169346b533e1af719815ed6536",
    "2026-12-17": "b2c8a87b1008733080e58f2c4e8557023032b98c",
    "2026-12-16": "f60956e6445278fd303a2ad6b38de08839582e28",
    "2026-12-15": "27a406274b8194943044e6bb027c0a3838fe73dc",
    "2026-12-14": "2810f0085b529a2cab9fc9f659dc556daf3db4e5",
    "2026-12-13": "0068adbe7d65a490e2068394b2819cb8a1dc58f0",
    "2026-12-12": "e502679ee2f1d36f2ed2aaeb10e8fc132ea8644a",
    "2026-12-11": "93effe389f1c47ca64f6763323c1bf0a9ec6987a",
    "2026-12-10": "2b500d432e1d57d00c92bb628f1202d8c0f0e67b",
    "2026-12-09": "a4fc69d224027cefabd7e4a8ea78e075bb08c69b",
}
SHA256 = "5ec99e6150ff7819aadcf247a70f0165e4d21d12fa517063dfbc18eb2fcfdffc"
SIZE = 190064470
HERE = Path(__file__).parent
ROOT = "https://huggingface.co/datasets/storesignalhq/fresh-jobs-sample"


def hash_text(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


class Record(NamedTuple):
    market: str
    key: str
    company: str
    title: str
    link: str
    place: str


def record(
    market: str, company: str, title: str, link: str, place: str
) -> Record | None:
    m = re.fullmatch(
        r"https://jobs\.smartrecruiters\.com/([^/]+)/(\d{10,})[^/?#]*", link or ""
    )
    if not m or not title or not company or market not in ("CN", "US"):
        return None
    return Record(
        market,
        m[2],
        company.strip().casefold(),
        re.sub(r"[\W_]+", "", title.casefold()),
        link,
        place,
    )


def test_merge(a: Record, b: Record, candidate: bool = False) -> bool:
    from jobs.facts import Facts
    from jobs.lifecycle import identity
    from jobs.stapply import requisition

    def adapter(x: Record) -> str | None:
        return identity(
            Facts(
                entity=hash_text(x.company),
                requisition=requisition(x.link) if candidate else hash_text(x.link),
            )
        )

    return adapter(a) == adapter(b)


def main() -> None:
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "jsa.settings")
    django.setup()
    from jobs.models import Posting

    withheld = {
        m[1]
        for url in Posting.objects.filter(
            link__startswith="https://jobs.smartrecruiters.com/"
        ).values_list("link", flat=True)
        if (m := re.search(r"/(\d{10,})", url))
    }
    versions = {}
    left: dict[str, Record] = {}
    right: dict[str, Record] = {}
    all_rows: dict[str, Record] = {}
    consumed: dict[str, set[str]] = {}
    for date, rev in REVISIONS.items():
        with urlopen(f"{ROOT}/raw/{rev}/jobs.csv", timeout=30) as r:
            data = r.read(2000001)
        if len(data) > 2000000:
            raise ValueError("budget")
        versions[date] = hashlib.sha256(data).hexdigest()
        for row in csv.DictReader(io.StringIO(data.decode("utf-8-sig"))):
            a = record(
                row["country"],
                row["company"],
                row["title"],
                row["url"],
                row["location"],
            )
            if a and a.key not in withheld and row["id"].endswith(":" + a.key):
                left.setdefault(a.key, a)
        time.sleep(0.7)
    from jobs.stapply import get

    body = get("smartrecruiters/jobs.parquet", SIZE)
    if hashlib.sha256(body).hexdigest() != SHA256:
        raise ValueError("different edition")
    file = import_module("pyarrow.parquet").ParquetFile(io.BytesIO(body))
    titles = {a.title for a in left.values()}
    for batch in file.iter_batches(
        columns=["company", "title", "country_iso", "location", "url"], batch_size=8000
    ):
        for r in batch.to_pylist():
            b = record(
                r["country_iso"], r["company"], r["title"], r["url"], r["location"]
            )
            if b and b.key not in withheld:
                all_rows[b.key] = b
            if b and b.key not in withheld and (b.key in left or b.title in titles):
                right[b.key] = b
    report = {}
    for region in ("CN", "US"):
        by_title: dict[str, list[Record]] = defaultdict(list)
        for b in right.values():
            if b.market == region and b.title:
                by_title[b.title].append(b)
        examples = []
        used: set[str] = set()
        consumed[region] = used
        for same in (True, False):
            chosen = 0
            for a in sorted(left.values(), key=lambda rec: hash_text(rec.key)):
                if a.market != region or a.key in used:
                    continue
                if same:
                    other = right.get(a.key)
                else:
                    other = next(
                        (
                            x
                            for x in sorted(
                                by_title[a.title], key=lambda rec: hash_text(rec.key)
                            )
                            if x.key != a.key
                            and x.key not in used
                            and x.company != a.company
                            and x.place != a.place
                        ),
                        None,
                    )
                if not other or other.market != region:
                    continue
                used.update((a.key, other.key))
                examples.append(
                    {
                        "pair": hash_text(a.key + "/" + other.key),
                        "same_req": same,
                        "merged": test_merge(a, other),
                        "url_equal": a.link == other.link,
                        "employer_equal": a.company == other.company,
                    }
                )
                chosen += 1
                if chosen == 50:
                    break
        counts = {
            key: sum(r["same_req"] == same and r["merged"] == match for r in examples)
            for key, same, match in (
                ("tp", True, True),
                ("fn", True, False),
                ("fp", False, True),
                ("tn", False, False),
            )
        }
        report[region] = {
            "counts": counts,
            "pairs": examples,
            "seen": sum(v.market == region for v in left.values()),
        }
        print(region, counts, flush=True)
    result = {
        "at": datetime.now(UTC).isoformat(),
        "credit": f"StoreSignal fresh jobs sample {ROOT} CC BY 4.0 × Stapply https://www.stapply.ai/terms CC0. Filtered pairs, hashed and compared.",
        "editions": versions,
        "stapply": SHA256,
        "excluded_local_ids": len(withheld),
        "result": report,
    }

    baseline = json.loads((HERE / "pairs.json").read_text(encoding="utf-8"))
    if baseline["editions"] != versions:
        raise ValueError("historical editions changed")
    results = {}
    for group, probe in report.items():
        if probe["pairs"] != baseline["result"][group]["pairs"]:
            raise ValueError("diagnostic cohort shifted")
        used = consumed[group]
        positives = []
        negatives = []

        def ordering(rec: Record) -> str:
            return hash_text("confirm-" + rec.key)

        for left_row in sorted(left.values(), key=ordering):
            if left_row.market != group or left_row.key in used:
                continue
            right_row = right.get(left_row.key)
            if right_row and right_row.market == group:
                positives.append((left_row, right_row))
                used.add(left_row.key)
                if len(positives) == 50:
                    break
        # Same title but different employers or different cities and different ATS IDs.
        groups: dict[str, list[Record]] = defaultdict(list)
        for b in sorted(all_rows.values(), key=ordering):
            if b.market != group or not b.title or b.key in used or not b.place:
                continue
            other = next(
                (
                    x
                    for x in groups[b.title]
                    if x.key not in used
                    and (
                        x.company != b.company
                        or x.place.split(",")[0].strip().casefold()
                        != b.place.split(",")[0].strip().casefold()
                    )
                ),
                None,
            )
            if other:
                negatives.append((b, other))
                used.update((b.key, other.key))
                if len(negatives) == 50:
                    break
            groups[b.title].append(b)
        metrics = {}
        for label, pairs in (("same", positives), ("different", negatives)):
            metrics[label] = [
                {
                    "pair": hash_text(x.key + "/" + y.key),
                    "before": test_merge(x, y),
                    "after": test_merge(x, y, True),
                }
                for x, y in pairs
            ]
            print(
                group,
                label,
                len(pairs),
                sum(bool(x["before"]) for x in metrics[label]),
                sum(bool(x["after"]) for x in metrics[label]),
            )
        results[group] = metrics
    with (HERE / "confirm.json").open("x", encoding="utf-8") as f:
        json.dump(
            {
                "at": datetime.now(UTC).isoformat(),
                "credit": result["credit"],
                "reference": "pairs.json",
                "holdout": results,
            },
            f,
            indent=1,
            ensure_ascii=False,
        )


if __name__ == "__main__":
    main()
