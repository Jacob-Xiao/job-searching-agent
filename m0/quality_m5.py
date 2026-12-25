"""M5 licensed preview. Count distinct opportunities per field, never transfer facts across variants."""

import csv
import json
import os
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import django


def main() -> None:
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "jsa.settings")
    django.setup()
    from jobs.facts import Facts
    from jobs.lifecycle import identity
    from jobs.matching import UNKNOWN, size
    from jobs.models import Posting
    from jobs.partners import PARTNERS
    from jobs.search import permitted_rows
    from jobs.stapply import requisition

    rows, _ = permitted_rows("china")
    directory = Path(__file__).parent
    with (directory / "queries.csv").open(encoding="utf-8-sig") as fh:
        qs = [r for r in csv.DictReader(fh) if r["region"] in ("BJ", "SH")]
    new = {*PARTNERS, "stapply-google", "stapply-eightfold"}

    def count(pool: list[Posting]) -> int:
        return len({r.job_id for r in pool})

    result: dict[str, Any] = {
        "time": datetime.now(UTC).isoformat(),
        "sources": PARTNERS,
        "cohorts": {},
    }
    for label, keys in [
        ("prior", {r.source_id for r in rows} - new),
        ("new", new),
        ("union", {r.source_id for r in rows}),
        *((key, {key}) for key in sorted(new)),
    ]:
        group = [r for r in rows if r.source_id in keys]
        other = [r for r in rows if r.source_id not in keys]
        fields: dict[str, list[Posting]] = {
            s: []
            for s in (
                "pay",
                "base_month",
                "experience",
                "general",
                "size",
                "mode",
                "all_four",
            )
        }
        canonical = set()
        for r in group:
            f = Facts.model_validate(r.facts)
            v = f.variants[0]
            p = v.salary
            checks = {
                "pay": bool(p),
                "base_month": bool(
                    p and p.period == "month" and p.basis == "base" and p.low
                ),
                "experience": bool(f.experience),
                "general": any(e.scope == "general" for e in f.experience),
                "size": size(f, 1) != UNKNOWN,
                "mode": v.mode in ("hybrid", "onsite"),
            }
            checks["all_four"] = all(
                checks[k] for k in ("pay", "experience", "size", "mode")
            )
            for field, ok in checks.items():
                if ok:
                    fields[field].append(r)
            if r.source_id in PARTNERS or r.source_id == "stapply-smartrecruiters":
                f.requisition = requisition(r.link)
            canonical.add(identity(f) or str(r.pk))
        queries = {}
        for q in qs:
            city = "CN-Beijing" if q["region"] == "BJ" else "CN-Shanghai"
            matched = [
                r
                for r in group
                if r.city == city and re.search(q["pattern"], r.title, re.IGNORECASE)
            ]
            queries[q["id"]] = [
                count(matched),
                count([r for r in matched if r in fields["mode"]]),
            ]
        data = {
            "rows": len(group),
            "unique": count(group),
            "canonical": len(canonical),
            "companies": len({r.company.casefold() for r in group}),
            "exclusive_links": len({r.link for r in group} - {r.link for r in other}),
            "exclusive_companies": len(
                {r.company.casefold() for r in group}
                - {r.company.casefold() for r in other}
            ),
            "fields": {k: count(v) for k, v in fields.items()},
            "queries": queries,
            "three_or_more": [sum(v[i] >= 3 for v in queries.values()) for i in (0, 1)],
            "cities": {
                c: count([r for r in group if r.city == c])
                for c in sorted({r.city for r in group})
            },
        }
        result["cohorts"][label] = data
        print(
            label,
            data["unique"],
            data["canonical"],
            data["fields"],
            data["three_or_more"],
        )
    with (directory / "quality_verified_m5.json").open("x", encoding="utf-8") as fh:
        json.dump(result, fh, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
