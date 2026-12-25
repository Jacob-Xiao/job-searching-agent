"""Run one normal limited sync per city. Only aggregate counters are exported."""

import csv
import json
import os
import re
from argparse import ArgumentParser
from collections import Counter
from http.client import HTTPException
from pathlib import Path
from typing import Any
from unittest.mock import patch
from urllib.parse import urlsplit

import django
from django.db import DatabaseError
from django.utils import timezone


def main() -> None:
    parser = ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    out = parser.parse_args().out
    if out.exists():
        parser.error("use a new output file")
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "jsa.settings")
    django.setup()
    from jobs import yubhub
    from jobs.ingestion import sync
    from jobs.models import Posting, SyncRun

    read = yubhub.read_feed
    with Path(__file__).with_name("queries.csv").open(encoding="utf-8-sig") as f:
        queries = list(csv.DictReader(f))
    cities: dict[str, Any] = {}
    result = {
        "started": timezone.now().isoformat(),
        "attribution": yubhub.CREDIT,
        "license": "https://creativecommons.org/licenses/by/4.0/",
        "changes": "filtered, normalized and aggregated",
        "cities": cities,
    }

    def capture(city: str) -> dict[str, Any]:
        feed = read(city)
        stats = cities[city]
        stats["rights_ok"] = feed.get("x-rights") == yubhub.RIGHTS
        stats["shape_ok"] = yubhub.legal(feed, city)
        if stats["shape_ok"]:
            stats["returned"] = len(feed["jobs"])
            stats["raw_modes"] = Counter(
                str(j.get("x-work-arrangement") or "unknown") for j in feed["jobs"]
            )
            stats["eligible_address_and_link"] = sum(
                yubhub.accepted(j, city) for j in feed["jobs"]
            )
        return feed

    for key, city in yubhub.FEEDS.items():
        stats: dict[str, Any] = {
            "url": f"https://feeds.yubhub.co/facet/city/{city}.json"
        }
        cities[city] = stats
        prior = dict(
            Posting.objects.filter(
                source_id=key, valid_until__gt=timezone.now()
            ).values_list("external_id", "content_hash")
        )
        try:
            with patch.object(yubhub, "read_feed", capture):
                count = sync(key)
        except (
            HTTPException,
            DatabaseError,
            OSError,
            ValueError,
            TypeError,
            OverflowError,
        ) as exc:
            stats["error"] = type(exc).__name__
            continue
        if not count:
            stats["skipped"] = True
            continue
        last = SyncRun.objects.filter(source_id=key, state="ok").latest("pk")
        rows = list(
            Posting.objects.filter(
                observed=last, status="open", valid_until__gt=timezone.now()
            )
        )
        current = {r.external_id: r.content_hash for r in rows}
        overlap = current.keys() & prior.keys()
        stats["delta"] = {
            "prior_valid": len(prior),
            "same_id": len(overlap),
            "new_to_sample": len(current.keys() - prior.keys()),
            "absent_from_page": len(prior.keys() - current.keys()),
            "changed_payload": sum(prior[i] != current[i] for i in overlap),
        }
        stats.update(
            checked=last.finished.isoformat() if last.finished else None,
            accepted=len(rows),
            unique_links=len({r.link for r in rows}),
            opportunities=len({r.job_id for r in rows}),
            companies=len({r.company for r in rows}),
            with_skills=sum(bool(r.skills) for r in rows),
            modes=Counter(r.facts["variants"][0]["mode"] for r in rows),
            domains=Counter(urlsplit(r.link).hostname for r in rows),
        )
        area = {"beijing": "BJ", "shanghai": "SH"}.get(city)
        if area:
            stats["title_only"] = {}
            for query in queries:
                if query["region"] != area:
                    continue
                hits = [
                    r
                    for r in rows
                    if re.search(query["pattern"], r.title, re.IGNORECASE)
                ]
                stats["title_only"][query["id"]] = {
                    "all": len({r.job_id for r in hits}),
                    "confirmed_local": len(
                        {
                            r.job_id
                            for r in hits
                            if r.facts["variants"][0]["mode"] in ("onsite", "hybrid")
                        }
                    ),
                }
    with out.open("x", encoding="utf-8") as f:
        json.dump(result, f, indent=2, ensure_ascii=False)
        f.write("\n")
    print(
        json.dumps(
            {
                k: (s.get("returned"), s.get("accepted"), s.get("error"))
                for k, s in cities.items()
            }
        )
    )
    if any("error" in s or "skipped" in s for s in cities.values()):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
