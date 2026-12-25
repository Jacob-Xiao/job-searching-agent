"""Reproducible country and city counts. No public advert text is written."""

import csv
import hashlib
import json
import os
import re
from argparse import ArgumentParser
from collections import Counter
from datetime import UTC, datetime
from http.client import HTTPException
from pathlib import Path
from typing import Any

import django


def main() -> None:
    cli = ArgumentParser()
    cli.add_argument("--out", required=True, type=Path)
    cli.add_argument("--compare-local", action="store_true")
    cli.add_argument("--sample-links", action="store_true")
    args = cli.parse_args()
    if args.out.exists():
        cli.error("choose a new output")
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "jsa.settings")
    django.setup()
    from jobs.stapply import PROVIDERS, choose, download, manifest, select

    with Path(__file__).with_name("queries.csv").open(encoding="utf-8-sig") as f:
        queries = [r for r in csv.DictReader(f) if r["region"] in ("BJ", "SH")]

    def coverage(data: list[dict[str, Any]]) -> dict[str, int]:
        return {
            q["id"]: len(
                {
                    r["url"]
                    for r in data
                    if r["city"]
                    == {"BJ": "CN-Beijing", "SH": "CN-Shanghai"}[q["region"]]
                    and re.search(q["pattern"], r["title"], re.IGNORECASE)
                }
            )
            for q in queries
        }

    stats: dict[str, Any] = {}
    links: dict[str, Any] = {}
    allrows = []
    selected = []
    idx = manifest()
    prior_time = (
        datetime.fromisoformat(
            json.loads(
                Path(__file__).with_name("stapply_m3.json").read_text(encoding="utf8")
            )["time"]
        )
        if args.compare_local
        else None
    )
    for name in PROVIDERS:
        try:
            raw, meta = download(name, idx)
            rows = [x for r in raw if (x := select(name, r))]
        except (OSError, HTTPException, ValueError, KeyError, TypeError) as e:
            stats[name] = {"error": type(e).__name__}
            print(name, type(e).__name__, str(e)[:84], flush=True)
            continue
        limited = choose(rows)
        stats[name] = meta | {
            "cities": Counter(r["city"] for r in rows),
            "modes": Counter(r["mode"] for r in rows),
            "companies": len({r["company"] for r in rows}),
            "with_date": sum(bool(r["posted"]) for r in rows),
            "employment": sum(bool(r["employment"]) for r in rows),
            "title_skills": sum(bool(r["skills"]) for r in rows),
            "hits": coverage(rows),
            "sample_size": len(limited),
            "sample_cities": Counter(r["city"] for r in limited),
        }
        if args.compare_local:
            from jobs.models import Posting

            previous = set(
                Posting.objects.filter(
                    source_id="stapply-" + name.replace("_", "-")
                ).values_list("external_id", flat=True)
            )
            ids = {hashlib.sha256(r["url"].encode()).hexdigest() for r in rows}
            stats[name]["observations"] = {
                "known_pay": sum(bool(r["salary"]) for r in rows),
                "known_years": sum(bool(r["experience"]) for r in rows),
                "known_profile": sum(bool(r.get("profile")) for r in rows),
                "latest_fetch": max(
                    (r["fetched"].isoformat() for r in rows), default=None
                ),
                "previous_local": len(previous),
                "still_selected": len(previous & ids),
                "outside_current_selection": len(previous - ids),
                "selected_not_in_prior_local": len(ids - previous),
                "after_previous_probe": sum(
                    r["posted"] is not None and r["posted"] > prior_time for r in rows
                ),
            }
        print(name, len(raw), len(rows), len(limited), stats[name]["modes"], flush=True)
        links[name] = [
            (r["url"], r["title"], r["city"])
            for r in sorted(
                limited, key=lambda r: hashlib.sha256(r["url"].encode()).digest()
            )[:10]
        ]
        allrows.extend(rows)
        selected.extend(limited)
    summary = {
        "time": datetime.now(UTC).isoformat(),
        "source": "https://www.stapply.ai/terms",
        "files": stats,
        "hits": coverage(allrows),
        "confirmed": coverage([r for r in allrows if r["mode"] != "unknown"]),
        "sample_hits": coverage(selected),
        "unique": len({r["url"] for r in allrows}),
    }
    with args.out.open("x", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
        f.write("\n")
    if args.sample_links:
        print(
            "LINKS"
            + json.dumps(
                {
                    k: v
                    for k, v in links.items()
                    if not args.compare_local
                    or k in {"beisen", "wintalent", "amazon", "apple", "ashby"}
                },
                ensure_ascii=False,
            )
        )


if __name__ == "__main__":
    main()
