"""Fresh, publisher-separated public benchmark. The input is never indexed by the app."""

import csv
import hashlib
import io
import json
import os
import re
import sys
from datetime import UTC, datetime
from importlib import import_module
from pathlib import Path
from typing import Any
from urllib.request import urlopen

import django

HERE = Path(__file__).parent
DATA = {
    "tech-jobs": (
        "65c6f88fe68ba36a4f29301c5af2eb9a5edf1957",
        48962572,
        "12c8391439d58ce24698c17e88b7c63bcccfdfbf7a1001cafce55a663c084a1e",
    ),
    "remote-jobs": (
        "3f2adbf5a124264972a8e666a39a33216353de36",
        31495237,
        "c377fe06e16948391b83454844860c4b94e1864d23069b71de0759962d475e11",
    ),
}


def digest(x: str) -> str:
    return hashlib.sha256(x.encode()).hexdigest()


def fetch(name: str) -> Any:
    rev, size, expected = DATA[name]
    with urlopen(
        f"https://huggingface.co/datasets/HeadcountLabs/{name}/resolve/{rev}/data/part-0.parquet",
        timeout=90,
    ) as r:
        raw = r.read(size + 1)
    if len(raw) != size or hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError("wrong publisher release")
    return import_module("pyarrow.parquet").ParquetFile(io.BytesIO(raw))


def seal() -> None:
    paths = [
        HERE / x
        for x in (
            "benchmark.py",
            "queries.csv",
            "exclusions.txt",
            "pairs.py",
            "prior_pairs.txt",
            "entry_checks.json",
            "releases.json",
        )
    ]
    paths += [
        Path("jobs") / (x + ".py")
        for x in (
            "search",
            "ranking",
            "matching",
            "facts",
            "natural",
            "contracts",
            "lifecycle",
            "stapply",
            "openjobdata",
            "approvals",
            "yubhub",
            "partners",
            "ingestion",
        )
    ]
    paths += [
        HERE.parent / "blind" / x
        for x in ("evaluate.py", "pairs.py", "pairs.json", "confirm.json")
    ]
    paths += [HERE.parent / "entries_m5.json", HERE / "collect.py"]
    records = {
        str(p.resolve().relative_to(Path.cwd()).as_posix()): digest(
            p.read_text(encoding="utf-8")
        )
        for p in paths
    }
    lock = HERE / "freeze.json"
    if sys.argv[1:] == ["--freeze"]:
        with lock.open("x", encoding="utf-8") as f:
            json.dump(
                {"at": datetime.now(UTC).isoformat(), "rules": records, "inputs": DATA},
                f,
                indent=2,
            )
        raise SystemExit(0)
    if json.loads(lock.read_text())["rules"] != records:
        raise ValueError("sealed code or data changed")


def sample() -> dict[str, dict[str, dict[str, str]]]:
    norm = import_module("m0.blind.evaluate").norm
    exclude = set((HERE / "exclusions.txt").read_text().splitlines())
    buckets: dict[str, dict[str, dict[str, str]]] = {
        g + "-" + s: {} for g in ("BJ", "SH", "US", "RM") for s in ("dev", "blind")
    }
    seen = set()
    for name in DATA:
        file = fetch(name)
        for batch in file.iter_batches(
            columns=[
                "employer_name",
                "title",
                "employment_type",
                "location_country",
                "location_city",
                "locations_json",
                "location_count",
                "work_arrangement",
            ],
            batch_size=4096,
        ):
            for r in batch.to_pylist():
                country = r.get("location_country")
                city = str(r.get("location_city") or "").casefold()
                if name == "remote-jobs":
                    loc = str(r.get("locations_json") or "")
                    if r.get("work_arrangement") != "remote" or not (
                        (
                            country in ("", None)
                            and re.search(
                                r"\b(?:worldwide|global remote|anywhere in the world|work from anywhere)\b",
                                loc,
                                re.IGNORECASE,
                            )
                        )
                        or (
                            len(set(re.findall(r'"country"\s*:\s*"([A-Z]{2})"', loc)))
                            > 1
                            and re.search(r'"country"\s*:\s*"CN"', loc)
                        )
                    ):
                        continue
                    group = "RM"
                elif (
                    r.get("work_arrangement") == "remote"
                    or r.get("location_count") != 1
                ):
                    continue
                elif country == "CN" and city in {
                    "beijing",
                    "北京",
                    "北京市",
                    "shanghai",
                    "上海",
                    "上海市",
                }:
                    group = "BJ" if city in ("beijing", "北京", "北京市") else "SH"
                elif country == "US" and city:
                    group = "US"
                else:
                    continue
                co = norm(r.get("employer_name") or "")
                title = norm(r.get("title") or "")
                key = digest(co + "|" + title)
                if not co or not title or key[:32] in exclude or key in seen:
                    continue
                seen.add(key)
                split = "blind" if int(digest("next-2026:" + co)[0], 16) < 8 else "dev"
                pool = buckets[group + "-" + split]
                if len(pool) < 400 or key < max(pool):
                    kind = norm(str(r.get("employment_type") or ""))
                    pool[key] = {
                        "company": r["employer_name"],
                        "title": r["title"],
                        "employment_types": {
                            "fulltime": "FULL_TIME",
                            "parttime": "PART_TIME",
                        }.get(kind, ""),
                    }
                    if len(pool) > 400:
                        del pool[max(pool)]
    employers = {
        s: {
            norm(v["company"])
            for k, group in buckets.items()
            if k.endswith(s)
            for v in group.values()
        }
        for s in ("dev", "blind")
    }
    if employers["dev"] & employers["blind"]:
        raise ValueError("company overlap")
    return buckets


def main() -> None:
    seal()
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "jsa.settings")
    django.setup()
    baseline = import_module("m0.blind.evaluate")
    with (HERE / "queries.csv").open(encoding="utf-8") as f:
        queries = list(csv.DictReader(f))
    patterns = {q["id"]: q["pattern"] for q in queries}
    scores: dict[str, Any] = {
        "source": "Headcount Labs https://headcountlabs.com · ODbL 1.0 / DbCL 1.0 · aggregate metrics only",
        "groups": {},
    }
    for name, pool in sample().items():
        out = baseline.measure(name, pool, queries, patterns) if pool else []
        scores["groups"][name] = {
            "n": len(pool),
            "employers": len({v["company"] for v in pool.values()}),
            "digest": digest("\n".join(sorted(pool))),
            "metrics": out,
            "summary": baseline.summary(out),
        }
        print(name, len(pool))
    for market, regions in (("CN", ("BJ", "SH")), ("overseas", ("US", "RM"))):
        scores[market] = baseline.summary(
            [r for g in regions for r in scores["groups"][g + "-blind"]["metrics"]]
        )
        print(market, scores[market])
    scores["at"] = datetime.now(UTC).isoformat()
    with (HERE / "scores.json").open("x", encoding="utf-8") as f:
        json.dump(scores, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
