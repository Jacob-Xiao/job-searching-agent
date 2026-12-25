"""Compare the released rule and the candidate on unseen SmartRecruiters IDs."""

import csv
import hashlib
import io
import json
import os
import re
from collections import defaultdict
from datetime import UTC, datetime
from importlib import import_module
from pathlib import Path
from typing import Any
from urllib.request import urlopen

import django

HERE = Path(__file__).parent
NEW = {
    "061005e77246fb744cded3b46c96f99b68fa829c": "2ccdbf531543477c2338229a7682fccce5a79eedba7542c8883535f49acdb54a",
    "bb5cbd373613c3d93db005a3d6150bacd2c7bc39": "8debebf0dbbec30698864b6706cded211d3c896591c172d54a57636d29d4c1ee",
}


def previous(a: Any, b: Any) -> bool:
    from jobs.stapply import safe

    def key(link: str) -> str:
        match = re.fullmatch(
            r"(https://jobs\.smartrecruiters\.com/[\w.-]+/\d{10,})(?:-[\w%().+-]*)?",
            link,
        )
        return match[1] if match and safe("stapply-smartrecruiters", link) else link

    return a.company == b.company and key(a.link) == key(b.link)


def main() -> None:
    import_module("m0.next.benchmark").seal()
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "jsa.settings")
    django.setup()
    from jobs.openjobdata import EDITIONS
    from jobs.stapply import get

    base = import_module("m0.blind.pairs")
    blocked = set((HERE / "prior_pairs.txt").read_text().splitlines())
    pages = json.loads((HERE / "entry_checks.json").read_text(encoding="utf-8"))
    seen = {v["urlhash"] for v in pages["new_source"]}
    seen.update(
        v["urlhash"]
        for v in json.loads(
            (HERE.parent / "entries_m5.json").read_text(encoding="utf-8")
        )["rows"]
    )
    left: dict[str, Any] = {}
    for ver, sha in NEW.items():
        with urlopen(f"{base.ROOT}/resolve/{ver}/jobs.csv", timeout=25) as r:
            data = r.read(2000001)
        if hashlib.sha256(data).hexdigest() != sha:
            raise ValueError("snapshot changed")
        for rec in csv.DictReader(io.StringIO(data.decode("utf-8-sig"))):
            row = base.record(
                rec["country"],
                rec["company"],
                rec["title"],
                rec["url"],
                rec["location"],
            )
            if (
                row
                and rec["id"].endswith(":" + row.key)
                and base.hash_text(row.link)[:16] not in seen
            ):
                left[row.key] = row
    storesignal = set(left)
    rev = list(EDITIONS)[-1]
    raw = (Path(".local/m5-ojd-full") / rev / "projection.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != EDITIONS[rev]:
        raise ValueError("unexpected projection")
    for r1 in json.loads(raw)["facts"]:
        row = base.record(
            "CN", r1["company"], r1["title"], r1["apply_url"], r1["location_city"]
        )
        if (
            row
            and r1["posting_id"].endswith("/" + row.key)
            and base.hash_text(row.link)[:16] not in seen
        ):
            left.setdefault(row.key, row)
    data = get("smartrecruiters/jobs.parquet", base.SIZE)
    if hashlib.sha256(data).hexdigest() != base.SHA256:
        raise ValueError("edition changed")
    file = import_module("pyarrow.parquet").ParquetFile(io.BytesIO(data))
    right = {}
    for batch in file.iter_batches(
        columns=["country_iso", "company", "title", "url", "location"], batch_size=4096
    ):
        for rec in batch.to_pylist():
            if rec["country_iso"] not in ("CN", "US"):
                continue
            row = base.record(
                rec["country_iso"],
                rec["company"],
                rec["title"],
                rec["url"],
                rec["location"],
            )
            if (
                row
                and base.hash_text(row.key) not in blocked
                and base.hash_text(row.link)[:16] not in seen
            ):
                right[row.key] = row
    result: dict[str, Any] = {
        "at": datetime.now(UTC).isoformat(),
        "credit": f"StoreSignal fresh jobs sample {base.ROOT} CC BY 4.0, OpenJobData Apache-2.0, Stapply CC0. Filtered, hashed and compared.",
        "excluded_prior": len(blocked),
    }
    for country in ("CN", "US"):
        used: set[str] = set()
        examples: list[dict[str, Any]] = []

        def order(x: Any) -> str:
            return base.hash_text("JSA-next:" + x.key)

        def score(
            a: Any,
            b: Any,
            source: str,
            used: set[str] = used,
            examples: list[dict[str, Any]] = examples,
        ) -> None:
            used.update([a.key, b.key])
            examples.append(
                {
                    "id": base.hash_text(a.key + "/" + b.key),
                    "source": source,
                    "positive": a.key == b.key,
                    "before": previous(a, b),
                    "after": base.test_merge(a, b, True),
                    "equal_name": a.company == b.company,
                }
            )

        for a in sorted(
            left.values(), key=lambda x: (x.key not in storesignal, order(x))
        ):
            b = right.get(a.key)
            if b and a.market == country and b.market == country and a.key not in used:
                score(a, b, "storesignal" if a.key in storesignal else "openjobdata")
                if len(examples) == 50:
                    break
        positives = len(examples)
        group: dict[str, list[Any]] = defaultdict(list)
        for b in sorted(right.values(), key=order):
            if b.key in used or b.market != country or not b.title or not b.place:
                continue
            other = next(
                (
                    x
                    for x in group[b.title]
                    if x.key not in used
                    and x.key != b.key
                    and (
                        x.company != b.company
                        or x.place.split(",")[0].strip().lower()
                        != b.place.split(",")[0].strip().lower()
                    )
                ),
                None,
            )
            if other:
                score(other, b, "stapply")
                if len(examples) - positives == 50:
                    break
            group[b.title].append(b)
        result[country] = {
            "positive": positives,
            "negative": len(examples) - positives,
            "pairs": examples,
        }
        print(
            country,
            positives,
            len(examples) - positives,
            [
                (
                    k,
                    sum(bool(v[k]) for v in examples if v["positive"]),
                    sum(bool(v[k]) for v in examples if not v["positive"]),
                )
                for k in ("before", "after")
            ],
        )
    with (HERE / "pairs.json").open("x", encoding="utf-8") as out:
        json.dump(result, out, indent=1, ensure_ascii=False)


if __name__ == "__main__":
    main()
