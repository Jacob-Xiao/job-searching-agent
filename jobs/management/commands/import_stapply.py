import hashlib
from datetime import timedelta
from http.client import HTTPException
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import DatabaseError
from django.utils import timezone

from jobs.lifecycle import Page, apply_page, begin, fail
from jobs.models import Posting
from jobs.reviewed import CHECKED, FILE_HASHES, UNTIL
from jobs.sources import allowed, prune, register
from jobs.stapply import FILES, TERMS, choose, download, manifest, requisition, select


def ingest(name: str, index: dict[str, Any]) -> int:
    key = "stapply-" + name.replace("_", "-")
    if FILES.get(key) != name:
        raise ValueError("unapproved system")
    src = register(key)
    if not allowed(src, "fetch") or (
        src.checked_at and timezone.now() - src.checked_at < timedelta(hours=12)
    ):
        return 0
    run = begin(src, "CN-five-cities", False)
    try:
        raw, meta = download(name, index)
        if name in FILE_HASHES:
            if meta.get("sha256") != FILE_HASHES[name] or timezone.now() >= UNTIL:
                raise ValueError("individual entry checks required")
            raw = [
                item
                for item in raw
                if isinstance(item.get("url"), str)
                and hashlib.sha256(item["url"].encode()).hexdigest() in CHECKED
            ]
        rows = choose([r for item in raw if (r := select(name, item))], limit=300)
        now = timezone.now()
        result = []
        for r in rows:
            end = min(
                src.expires_at,
                r["fetched"] + timedelta(hours=72),
                r["deadline"] or src.expires_at,
            )
            digest = hashlib.sha256(r["url"].encode()).hexdigest()
            if name in FILE_HASHES:
                end = min(end, UNTIL)
                r["proof"]["review"] = "原站标题、城市及申请入口 · 2026-12-24"
                if r.get("profile"):
                    r["profile"]["trusted"] = CHECKED[digest] == r["company"]
            facts = {
                "entity": hashlib.sha256(
                    r["company"].casefold().strip().encode()
                ).hexdigest(),
                "requisition": requisition(r["url"]),
                "posted_at": r["posted"].isoformat() if r["posted"] else None,
                "employment": r["employment"],
                "experience": r["experience"],
                "profile": r.get("profile"),
                "variants": [
                    {
                        "city": r["city"],
                        "mode": r["mode"],
                        "path": "location / "
                        + r["proof"].get("mode", "workplace_type"),
                        "salary": r["salary"],
                    }
                ],
                "paths": {
                    **r["proof"],
                    "role": "title",
                    "company": "company",
                    "skills": "title (literal)",
                    "entry": "url",
                    "employment": "employment_type",
                    "date": "posted_at",
                    "file": meta.get("sha256", ""),
                    "observed": r["fetched"].isoformat(),
                },
                "parser": "m5.1",
            }
            result.append(
                Posting(
                    source=src,
                    version=src.policy_version,
                    external_id=digest,
                    title=r["title"],
                    company=r["company"],
                    city=r["city"],
                    remote=False,
                    skills=r["skills"],
                    link=r["url"],
                    attribution_url=TERMS,
                    facts=facts,
                    deadline=r["deadline"],
                    checked_at=now,
                    valid_until=end,
                )
            )
        apply_page(run, Page(result))
    except Exception as exc:
        fail(run, exc)
        raise
    return run.count


class Command(BaseCommand):
    help = "Explicit CC0 file preview. Requires the optional PyArrow reader."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--source", action="append", choices=list(FILES.values()), required=True
        )

    def handle(self, *args: Any, **options: Any) -> None:
        prune()
        idx = None
        failures = []
        for name in dict.fromkeys(options["source"]):
            if not allowed(register("stapply-" + name.replace("_", "-")), "fetch"):
                self.stdout.write(name + ": skipped by policy")
                continue
            try:
                if idx is None:
                    idx = manifest()
                n = ingest(name, idx)
                self.stdout.write(f"{name}: {n}")
            except (
                HTTPException,
                DatabaseError,
                OSError,
                ImportError,
                TypeError,
                ValueError,
                KeyError,
                OverflowError,
            ) as exc:
                failures.append(name + " " + type(exc).__name__)
        if failures:
            raise CommandError(", ".join(failures))
