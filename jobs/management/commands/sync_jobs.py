from http.client import HTTPException
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import DatabaseError

from jobs.ingestion import sync
from jobs.openjobdata import KEY
from jobs.sources import CATALOG, DEMO, prune
from jobs.stapply import FILES
from jobs.yubhub import FEEDS


class Command(BaseCommand):
    help = "Use --mainland, --source or --prune to update local job data."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--pages", type=int, choices=(1, 2), default=1)
        parser.add_argument("--resume", action="store_true")
        group = parser.add_mutually_exclusive_group()
        group.add_argument(
            "--source", choices=[k for k in CATALOG if k not in FILES and k != KEY]
        )
        group.add_argument("--mainland", action="store_true")
        group.add_argument("--prune", action="store_true")

    def handle(self, *args: Any, **opts: Any) -> None:
        if opts["prune"]:
            prune()
            return
        keys = (
            [opts["source"]]
            if opts["source"]
            else list(FEEDS)
            if opts["mainland"]
            else [key for key in DEMO if key in CATALOG]
        )
        if not keys:
            self.stdout.write(self.help)
            return
        failed = []
        for key in keys:
            try:
                n = sync(key, pages=opts["pages"], resume=opts["resume"])
            except (
                HTTPException,
                DatabaseError,
                OSError,
                ValueError,
                TypeError,
                OverflowError,
            ) as exc:
                failed.append(f"{key}: {type(exc).__name__}")
                continue
            self.stdout.write(
                f"{key}: {n}" if n else f"{key}: skipped by policy or interval"
            )
        if failed:
            raise CommandError(", ".join(failed))
