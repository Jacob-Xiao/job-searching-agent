import json
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser

from jobs.health import describe
from jobs.models import Source


class Command(BaseCommand):
    help = "Report recent sync quality and alert on two failures or a 20-point increase in missing fields."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--fail-on-alert", action="store_true")

    def handle(self, *args: Any, **opts: Any) -> None:
        rows = [describe(src) for src in Source.objects.order_by("key")]
        self.stdout.write(json.dumps(rows, default=str))
        if opts["fail_on_alert"] and any(r["alerts"] for r in rows):
            raise CommandError("Source alert")
