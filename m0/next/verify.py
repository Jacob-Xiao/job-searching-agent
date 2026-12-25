"""Offline validation of the frozen experiment and the aggregate import receipts."""

import csv
import json
from datetime import datetime
from importlib import import_module
from pathlib import Path
from typing import Any

from .benchmark import HERE, digest


def read(path: str) -> dict[str, Any]:
    return dict(json.loads((HERE / path).read_text(encoding="utf-8")))


def require(ok: bool, name: str) -> None:
    if not ok:
        raise ValueError(name)


def main() -> None:
    lock = read("freeze.json")
    for p, expected in lock["rules"].items():
        require(digest(Path(p).read_text(encoding="utf-8")) == expected, p)
    at = datetime.fromisoformat(lock["at"])
    scores = read("scores.json")
    pairs = read("pairs.json")
    require(all(datetime.fromisoformat(x["at"]) > at for x in (pairs, scores)), "time")
    summary = import_module("m0.blind.evaluate").summary
    with (HERE / "queries.csv").open(encoding="utf-8") as f:
        queries = list(csv.DictReader(f))
    require(len(queries) == len({q["id"] for q in queries}) == 120, "query identity")
    for market, regions in (("CN", ("BJ", "SH")), ("overseas", ("US", "RM"))):
        held = []
        n = 0
        for region in regions:
            for split, count in (("dev", 20), ("blind", 10)):
                part = scores["groups"][region + "-" + split]
                n += part["n"]
                ids = [
                    q["id"]
                    for q in queries
                    if q["region"] == region and q["split"] == split
                ]
                metrics = part["metrics"]
                require(len(ids) == count and ids == [r["id"] for r in metrics], region)
                require(summary(metrics) == part["summary"], region + " summary")
                if split == "blind":
                    held.extend(metrics)
        require(n >= 300 and summary(held) == scores[market], market)
        print(market, n, scores[market])
    seen = set()
    for market in ("CN", "US"):
        group = pairs[market]
        rows = group["pairs"]
        require(
            len(rows) == 100
            and group["positive"]
            == group["negative"]
            == sum(r["positive"] for r in rows)
            == 50,
            market + " pair counts",
        )
        for row in rows:
            require(row["id"] not in seen, "repeated pair")
            seen.add(row["id"])
        for rule in ("before", "after"):
            tp = sum(r[rule] for r in rows if r["positive"])
            fp = sum(r[rule] for r in rows if not r["positive"])
            print(market, rule, "TP", tp, "FP", fp)
    versions = json.loads((HERE / "releases.json").read_text())
    audit = read("post_review.json")
    runs = audit["runs"]
    require(
        len(versions) == len(runs) == 2 and audit["checkpoint"] == runs[-1]["pk"],
        "checkpoint",
    )
    for version, run in zip(versions, runs, strict=True):
        require(
            version["rev"] == run["snapshot"]
            and version["shards"] == 64
            and run["complete"]
            and run["authoritative"]
            and run["state"] == "ok"
            and run["quality"]["received"] == run["count"],
            "receipt",
        )
    require(
        audit["visible"]["links"]
        == audit["without_new_source"]["links"] + audit["exclusive_links"],
        "link count",
    )
    require(audit["new_source"]["rows"] == audit["status"]["open"], "preview count")
    first = read("entry_checks.json")["new_source"]
    second = read("recheck.json")["browser"]
    reviewed = {r["urlhash"]: r["status"] == "matched" for r in first}
    reviewed.update({r["urlhash"]: r["ok"] for r in second})
    require(
        len(reviewed) == 51 and sum(reviewed.values()) == audit["status"]["open"],
        "entry checks",
    )
    for suffix in ("checks", "final"):
        details = read("detail_" + suffix + ".json")
        origin = read("remote" + ("_final" if suffix == "final" else "") + ".json")
        require(
            details["sample"]
            == origin["visible"]
            == len({r["hash"] for r in details["checks"]}),
            "detail coverage",
        )
        for record in details["checks"]:
            checked = datetime.fromisoformat(record["at"])
            end = datetime.fromisoformat(details.get("at", record["at"]))
            require(
                record["ok"]
                and record["http"] == 200
                and all(
                    record[k] for k in ("guid", "entry", "title", "region", "active")
                )
                and 0 <= record["age"] + (end - checked).total_seconds() < 900,
                "detail age or identity",
            )
    print("Verified", len(lock["rules"]), "frozen files and two releases")


if __name__ == "__main__":
    main()
