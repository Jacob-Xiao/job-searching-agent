"""Audit the original seal, including the two different queries.csv files."""

import json
import sys
from importlib import import_module
from pathlib import Path

HERE = Path(__file__).parent
# Supplemental checksum from the retained pre-run query payload, checked after
# scoring. Keep the original freeze and scorer byte-for-byte reproducible.
QUERY_SHA = "db9ee2e761232eb47cfd42b3b45b5c7e4321daad06872162fe814d0d5faff91d"


def verify() -> None:
    engine = import_module("m0.blind.evaluate")
    seal = json.loads((HERE / "freeze.json").read_text())
    paths = [
        Path("jobs") / p
        for p in (
            "contracts.py",
            "matching.py",
            "natural.py",
            "ranking.py",
            "search.py",
            "facts.py",
            "lifecycle.py",
        )
    ]
    paths.extend(
        [
            HERE / "exclude.txt",
            HERE / "evaluate.py",
            HERE.parent / "versions_m5.py",
            HERE.parent / "queries.csv",
        ]
    )
    got = {path.name: engine.sha(path.read_text(encoding="utf-8")) for path in paths}
    if (
        got != seal["rules"]
        or engine.sha((HERE / "queries.csv").read_text(encoding="utf-8")) != QUERY_SHA
    ):
        raise ValueError("query set or frozen code changed")
    if (engine.DIGEST, engine.REPO, engine.REV) != (
        seal["file"],
        seal["publisher"],
        seal["revision"],
    ):
        raise ValueError("source changed")
    if sys.argv[1:] == ["--replay"]:
        if (HERE / "scores.json").exists():
            raise FileExistsError("Use a separate copy with no scores.json")
        engine.main()
    scores = json.loads((HERE / "scores.json").read_text(encoding="utf-8"))
    for market, regions in (("CN", ("BJ", "SH")), ("overseas", ("US", "RM"))):
        rows = [
            item
            for region in regions
            for item in scores["groups"][region + "-blind"]["queries"]
        ]
        if len(rows) != 20 or engine.summary(rows) != scores[market]:
            raise ValueError("inconsistent aggregate")
    if (HERE / "confirm.json").exists():
        confirm = json.loads((HERE / "confirm.json").read_text(encoding="utf-8"))[
            "holdout"
        ]
        before = json.loads((HERE / "pairs.json").read_text(encoding="utf-8"))["result"]
        for market in ("CN", "US"):
            for label in ("same", "different"):
                original = {x["pair"] for x in before[market]["pairs"]}
                held = {x["pair"] for x in confirm[market][label]}
                if len(held) != 50 or held & original:
                    raise ValueError("invalid pair split")
    print("Frozen rules and both query sets verified. Aggregates checked.")


if __name__ == "__main__":
    verify()
