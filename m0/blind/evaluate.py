"""Isolated benchmark. No raw postings, network-derived URLs or provider labels enter the database."""

import csv
import gzip
import hashlib
import io
import json
import os
import re
import sys
import uuid
from datetime import UTC, datetime
from importlib import import_module
from pathlib import Path
from typing import Any

import django

HERE = Path(__file__).parent
REPO = "wjewell3/company-career-site-job-postings"
REV = "70e624b4ce2b3cc24f638f158f9e9d74d253f231"
DIGEST = "ff789d0cd7b9cc78aefe39490aba38ff9816bb47e3b10c117beeda5f4ee98d0f"
AT = datetime(2026, 12, 14, tzinfo=UTC)
Row = dict[str, str]


def sha(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def norm(s: str) -> str:
    return re.sub(r"[\W_]+", "", s.casefold())


def groups() -> dict[str, dict[str, Row]]:
    excluded = set((HERE / "exclude.txt").read_text().splitlines())
    data = import_module("m0.versions_m5").download(
        REPO, REV, "data/job_postings.csv.gz", DIGEST, 30000000
    )
    seen: set[str] = set()
    buckets: dict[str, dict[str, Row]] = {
        g + "-" + fold: {}
        for g in ("BJ", "SH", "US", "RM")
        for fold in ("dev", "blind")
    }
    with gzip.open(io.BytesIO(data), "rt", encoding="utf-8-sig") as fh:
        for row in csv.DictReader(fh):
            loc = row["location"].casefold().strip()
            country = row["country"].upper()
            remote = (
                row["remote"].lower() == "true"
                or row["work_arrangement"].lower() == "remote"
            )
            if (
                remote
                and re.search(
                    r"\b(?:worldwide|anywhere in the world|global remote|work from anywhere)\b",
                    loc,
                )
                and country == ""
            ):
                region = "RM"
            elif (
                country == "US"
                and not remote
                and loc
                and not re.search(r"remote|hybrid|worldwide", loc)
            ):
                region = "US"
            elif (
                country in ("CN", "")
                and not remote
                and re.search(r"\bbeijing\b|北京", loc)
                and not re.search("shanghai|上海", loc)
            ):
                region = "BJ"
            elif (
                country in ("CN", "")
                and not remote
                and re.search(r"\bshanghai\b|上海", loc)
                and not re.search("beijing|北京", loc)
            ):
                region = "SH"
            else:
                continue
            company = norm(row["company"])
            title = norm(row["title"])
            if not company or not title or sha(company) in excluded:
                continue
            fold = "blind" if int(sha("M5-A:" + company)[0], 16) < 8 else "dev"
            bucket = buckets[region + "-" + fold]
            key = sha(company + "|" + title)
            if key in seen:
                continue
            seen.add(key)
            # Keep the smallest 250 digests per stratum, not the first 250 rows.
            if key not in bucket and (len(bucket) < 250 or key < max(bucket)):
                bucket[key] = row
                if len(bucket) > 250:
                    del bucket[max(bucket)]
    return buckets


def relevant(row: Row, q: Row, patterns: dict[str, str]) -> bool:
    # Oracle uses the publisher's raw fields, separately from the product predicates.
    if q["job_type"] and q["job_type"].upper() not in row["employment_types"].split(
        "|"
    ):
        return False
    tag = q["gold"]
    if tag == "all":
        return True
    if tag == "vendor_director":
        return row["seniority"].lower() == "director"
    if tag == "vendor_marketing":
        return any("marketing" in s.lower() for s in row["job_categories"].split("|"))
    return bool(re.search(patterns[tag], row["title"], re.IGNORECASE))


def measure(
    group: str, pool: dict[str, Row], queries: list[Row], patterns: dict[str, str]
) -> list[dict[str, Any]]:
    from jobs.contracts import SearchSpec
    from jobs.models import Posting
    from jobs.natural import Clarify, understand
    from jobs.search import ranked

    candidates = []
    for key, r in sorted(pool.items()):
        kind = r["employment_types"].lower()
        if kind not in ("part_time", "full_time", "contract", "intern"):
            kind = ""
        candidates.append(
            Posting(
                pk=uuid.UUID(key[:32]),
                title=r["title"],
                company=r["company"],
                checked_at=AT,
                facts={"employment": kind or None, "variants": [{"mode": "unknown"}]},
            )
        )
    results = []
    ids = [str(p.pk) for p in candidates]
    for q in queries:
        if q["region"] + "-" + q["split"] != group:
            continue
        spec = None
        try:
            for turn in q["text"].split("|"):
                spec = understand(turn, spec)
        except Clarify:
            spec = None
        if q["action"] == "clarify":
            results.append({"id": q["id"], "parsed": spec is None})
            continue
        expected = SearchSpec.model_validate(
            {
                "must": {
                    "role_any": [q["role"]] if q["role"] else [],
                    "employment_any": [q["job_type"]] if q["job_type"] else [],
                }
            }
        )
        gold = {
            uid
            for uid, ref in zip(ids, sorted(pool))
            if relevant(pool[ref], q, patterns)
        }
        scores, _ = ranked(candidates, expected, AT)
        hits = [
            i
            for i in sorted(scores, key=lambda uid: scores[uid]["sort"])
            if scores[i]["best"].state == "matches"
        ]
        top = len(set(hits[:10]) & gold)
        found = len(set(hits[:50]) & gold)
        results.append(
            {
                "id": q["id"],
                "parsed": spec == expected,
                "gold": len(gold),
                "matches": len(hits),
                "tp10": top,
                "tp50": found,
                "wrong": len(set(hits) - gold),
                "p10": top / 10 if len(gold) >= 10 else None,
                "r50": found / len(gold) if 1 <= len(gold) <= 50 else None,
            }
        )
    return results


def summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {
        "parsed": sum(x["parsed"] for x in rows),
        "queries": len(rows),
    }
    for name in ("p10", "r50"):
        vals = [r[name] for r in rows if r.get(name) is not None]
        out[name] = {
            "n": len(vals),
            "macro": round(sum(vals) / len(vals), 5) if vals else None,
        }
    empty = [r for r in rows if r.get("gold") == 0]
    sparse = [r for r in rows if 0 < r.get("gold", 0) < 10]
    out["empty"] = [sum(x["matches"] == 0 for x in empty), len(empty)]
    out["sparse"] = [sum(x["tp50"] > 0 for x in sparse), len(sparse)]
    out["misses_sparse"] = sum(x["gold"] - x["tp50"] for x in sparse)
    return out


def main() -> None:
    paths = [
        Path("jobs") / (s + ".py")
        for s in (
            "contracts",
            "matching",
            "natural",
            "ranking",
            "search",
            "facts",
            "lifecycle",
        )
    ]
    paths.extend(
        [
            HERE / "queries.csv",
            HERE / "exclude.txt",
            HERE / "evaluate.py",
            HERE.parent / "versions_m5.py",
            HERE.parent / "queries.csv",
        ]
    )
    locked = {p.name: sha(p.read_text(encoding="utf-8")) for p in paths}
    freeze = HERE / "freeze.json"
    if sys.argv[1:] == ["--freeze"]:
        with freeze.open("x") as f:
            json.dump(
                {
                    "frozen": datetime.now(UTC).isoformat(),
                    "publisher": REPO,
                    "revision": REV,
                    "file": DIGEST,
                    "rules": locked,
                },
                f,
                indent=2,
            )
        return
    seal = json.loads(freeze.read_text())
    if seal["rules"] != locked or seal["file"] != DIGEST:
        raise ValueError("frozen benchmark changed")
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "jsa.settings")
    django.setup()
    with (HERE / "queries.csv").open(encoding="utf-8") as f:
        queries = list(csv.DictReader(f))
    with (HERE.parent / "queries.csv").open(encoding="utf-8-sig") as f:
        patterns = {q["id"].split("-")[1]: q["pattern"] for q in csv.DictReader(f)}
    patterns.update(
        engineer=r"\bengineers?\b|工程师",
        design=r"\bdesigners?\b|设计师",
        finance=r"\bfinance\b|财务",
        manager=r"\bmanagers?\b|经理",
        pilot="星舰领航官",
    )
    pools = groups()
    employers = {
        fold: {
            norm(x["company"])
            for k, g in pools.items()
            if k.endswith(fold)
            for x in g.values()
        }
        for fold in ("dev", "blind")
    }
    if employers["dev"] & employers["blind"]:
        raise ValueError("employer leak")
    result: dict[str, Any] = {
        "evaluated": datetime.now(UTC).isoformat(),
        "credit": f"https://huggingface.co/datasets/{REPO} · CC BY 4.0 · filtered and scored",
        "groups": {},
    }
    for key, pool in pools.items():
        metrics = measure(key, pool, queries, patterns)
        result["groups"][key] = {
            "n": len(pool),
            "employers": len({norm(r["company"]) for r in pool.values()}),
            "pool_sha256": sha("\n".join(sorted(pool))),
            "queries": metrics,
            "scores": summary(metrics),
        }
    for market, regions in (("CN", ("BJ", "SH")), ("overseas", ("US", "RM"))):
        result[market] = summary(
            [r for g in regions for r in result["groups"][g + "-blind"]["queries"]]
        )
        print(market, result[market])
    with (HERE / "scores.json").open("x", encoding="utf-8") as f:
        json.dump(result, f, indent=1, ensure_ascii=False)


if __name__ == "__main__":
    main()
