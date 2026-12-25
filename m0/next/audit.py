"""Measure the visible population using the same read-time gates as search."""

import hashlib
import json
import os
from collections import Counter, defaultdict
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

import django

if TYPE_CHECKING:
    from jobs.models import Posting

HERE = Path(__file__).parent


def stats(rows: list["Posting"]) -> dict[str, Any]:
    from jobs.facts import Facts
    from jobs.matching import UNKNOWN, size

    groups: dict[str, set[str]] = defaultdict(set)
    fields: Counter[str] = Counter()
    jobs: dict[str, set[str]] = defaultdict(set)
    for p in rows:
        f = Facts.model_validate(p.facts)
        jobs[p.link].add(str(p.job_id))
        pay = [
            v.salary for v in f.variants if v.salary and (v.salary.low or v.salary.high)
        ]
        flags = {
            "salary": bool(pay),
            "experience": bool(f.experience),
            "size": size(f, 1) != UNKNOWN,
            "mode": any(v.mode in ("onsite", "hybrid") for v in f.variants),
        }
        flags.update(
            all_four=all(flags.values()),
            general=any(v.scope == "general" for v in f.experience),
            base_cny_month=any(
                v.currency == "CNY"
                and v.basis == "base"
                and v.period == "month"
                and not v.estimated
                for v in pay
            ),
            hybrid=any(v.mode == "hybrid" for v in f.variants),
        )
        for k, v in flags.items():
            fields[k] += int(v)
            if v:
                groups[k].add(p.link)
    return {
        "rows": len(rows),
        "links": len(jobs),
        "opportunities": len({p.job_id for p in rows}),
        "multiple": sum(len(v) > 1 for v in jobs.values()),
        "employers": len({p.company.casefold() for p in rows}),
        "fields_by_link": {k: len(groups[k]) for k in fields},
        "fields_by_row": fields,
        "cities_by_link": {
            c: len({p.link for p in rows if p.city == c})
            for c in sorted({p.city for p in rows})
        },
    }


def main() -> None:
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "jsa.settings")
    django.setup()
    from django.utils import timezone

    from jobs.models import Checkpoint, Posting, Source, SyncRun
    from jobs.openjobdata import EDITIONS, KEY, MEMBERS, SCOPE, read_edition
    from jobs.search import permitted_rows

    src = Source.objects.get(pk=KEY)
    versions = []
    for rev in EDITIONS:
        entries, _ = read_edition(src, rev)

        keys = "".join(sorted(p.external_id for p in entries))
        if hashlib.sha256(keys.encode()).hexdigest() != MEMBERS[rev]:
            raise ValueError("expired or inconsistent membership")
        versions.append(
            {
                p.external_id: (
                    p.title,
                    p.company,
                    p.city,
                    p.deadline,
                    p.facts["variants"],
                    p.facts["experience"],
                    p.facts.get("employment"),
                    p.facts.get("posted_at"),
                )
                for p in entries
            }
        )
    a, b = versions
    same = a.keys() & b.keys()
    runs = list(
        SyncRun.objects.filter(source=src, scope=SCOPE)
        .order_by("generation")
        .values(
            "pk",
            "generation",
            "state",
            "started",
            "finished",
            "count",
            "pages",
            "quality",
            "authoritative",
            "complete",
            "snapshot",
        )
    )
    cp = Checkpoint.objects.get(source=src, scope=SCOPE, authoritative=True)
    if [r["snapshot"] for r in runs if r["complete"] and r["state"] == "ok"] != list(
        EDITIONS
    ) or cp.latest_id != runs[-1]["pk"]:
        raise ValueError("not current")
    rows, _ = permitted_rows("china")
    old = [p for p in rows if p.source_id != KEY]
    added = [p for p in rows if p.source_id == KEY]
    data = {
        "at": timezone.now(),
        "scope": SCOPE,
        "runs": runs,
        "checkpoint": cp.latest_id,
        "changes": {
            "retained": len(same),
            "new": len(b.keys() - a.keys()),
            "absent": len(a.keys() - b.keys()),
            "changed_business_fields": sum(a[k] != b[k] for k in same),
        },
        "status": Counter(
            Posting.objects.filter(source=src).values_list("status", flat=True)
        ),
        "by_host": Counter(urlsplit(p.link).hostname for p in added),
        "exclusive_links": len({p.link for p in added} - {p.link for p in old}),
        "exclusive_opportunities": len(
            {p.job_id for p in added} - {p.job_id for p in old}
        ),
        "exclusive_names": len(
            {p.company.casefold() for p in added} - {p.company.casefold() for p in old}
        ),
        "by_source": Counter(p.source_id for p in rows),
        "visible": stats(rows),
        "without_new_source": stats(old),
        "new_source": stats(added),
    }
    with (HERE / "post_review.json").open("x", encoding="utf-8") as out:
        json.dump(data, out, default=str, ensure_ascii=False, indent=2)
    print(data["visible"], data["changes"])


if __name__ == "__main__":
    main()
