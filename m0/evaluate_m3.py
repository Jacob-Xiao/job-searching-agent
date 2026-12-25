"""Measure the licensed preview only. No titles, identifiers or links are exported."""

import csv
import json
import os
import re
import time
from argparse import ArgumentParser
from pathlib import Path
from typing import Any

import django
from django.utils import timezone


def main() -> None:
    cli = ArgumentParser()
    cli.add_argument("--out", type=Path, required=True)
    args = cli.parse_args()
    if args.out.exists():
        cli.error("choose a new file")
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "jsa.settings")
    django.setup()
    from jobs.contracts import SearchSpec
    from jobs.search import permitted_rows, ranked
    from jobs.stapply import FILES, TERMS
    from jobs.yubhub import CREDIT, FEEDS

    start = time.monotonic()
    rows, states = permitted_rows("china")
    with Path(__file__).with_name("queries.csv").open(encoding="utf-8-sig") as f:
        qs = [r for r in csv.DictReader(f) if r["region"] in ("BJ", "SH")]
    now = timezone.now()
    result: dict[str, Any] = {
        "checked_at": now.isoformat(),
        "credit": CREDIT,
        "license": "https://creativecommons.org/licenses/by/4.0/",
        "changes": "normalized sample, filters, URL deduplication and counts",
        "dataset": TERMS,
        "states": states,
        "cohorts": {},
    }
    for name, keys in [
        ("YubHub", list(FEEDS)),
        ("Stapply", list(FILES)),
        ("union", [*FILES, *FEEDS]),
    ]:
        jobs = [x for x in rows if x.source_id in keys]

        def count(items: list[Any]) -> int:
            return len({x.job_id for x in items})

        counts = {
            field: count([r for r in jobs if r.facts.get(field)])
            for field in ("employment", "posted_at", "profile", "experience")
        }
        counts["skills"] = count([r for r in jobs if r.skills])
        counts["mode"] = count(
            [r for r in jobs if r.facts["variants"][0]["mode"] in ("onsite", "hybrid")]
        )
        counts["salary"] = count(
            [r for r in jobs if r.facts["variants"][0].get("salary")]
        )
        counts["verified_employer"] = count(
            [r for r in jobs if (r.facts.get("profile") or {}).get("trusted")]
        )
        counts["base_monthly"] = count(
            [
                r
                for r in jobs
                if (p := r.facts["variants"][0].get("salary"))
                and p.get("basis") == "base"
                and p.get("period") == "month"
                and p.get("low")
            ]
        )
        counts["four_fields"] = count(
            [
                r
                for r in jobs
                if r.facts.get("experience")
                and (r.facts.get("profile") or {}).get("trusted")
                and r.facts["variants"][0].get("salary")
                and r.facts["variants"][0].get("mode") in ("onsite", "hybrid")
            ]
        )
        measurements = {}
        for q in qs:
            loc = "CN-Beijing" if q["region"] == "BJ" else "CN-Shanghai"
            subset = [r for r in jobs if r.city == loc]
            literal = count(
                [
                    r
                    for r in subset
                    if q["title_keyword"].casefold() in r.title.casefold()
                ]
            )
            hits = [
                r for r in subset if re.search(q["pattern"], r.title, re.IGNORECASE)
            ]
            confirmed = count(
                [
                    r
                    for r in hits
                    if r.facts["variants"][0]["mode"] in ("onsite", "hybrid")
                ]
            )
            roles = {
                "SE": "software",
                "BE": "backend_engineer",
                "DA": "data_analyst",
                "PM": "product_manager",
                "SA": "sales",
                "BD": "business_development",
                "CS": "support",
                "OP": "operations",
                "SC": "supply_chain",
                "QA": "qa",
            }
            spec = SearchSpec.model_validate(
                {
                    "must": {
                        "role_any": [roles[q["id"].split("-")[1]]],
                        "work_options_any": [{"city_any": [loc]}],
                    }
                }
            )
            records, _ = ranked(subset, spec, now)
            top = sorted(records.values(), key=lambda x: x["sort"])[:10]
            measurements[q["id"]] = {
                "literal": literal,
                "frozen_regex": count(hits),
                "explicit_local": confirmed,
                "m3_top10_matching_frozen_pattern": sum(
                    bool(re.search(q["pattern"], x["row"].title, re.IGNORECASE))
                    for x in top
                ),
            }
        result["cohorts"][name] = {
            "rows": len(jobs),
            "unique": count(jobs),
            "links": len({r.link for r in jobs}),
            "companies": len({x.company for x in jobs}),
            "fields": counts,
            "cities": {
                c: count([r for r in jobs if r.city == c])
                for c in sorted({r.city for r in jobs})
            },
            "measurements": measurements,
            "at_least_3": {
                k: sum(v[k] >= 3 for v in measurements.values())
                for k in next(iter(measurements.values()))
            },
        }
    result["seconds"] = round(time.monotonic() - start, 2)
    with args.out.open("x", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
        f.write("\n")
    for name, val in result["cohorts"].items():
        print(name, {k: v for k, v in val.items() if k != "measurements"})


if __name__ == "__main__":
    main()
