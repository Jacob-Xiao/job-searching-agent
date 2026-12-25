from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser

from jobs.models import Source
from jobs.sources import CATALOG, policy


class Command(BaseCommand):
    help = "Change one source's policy. Switching modes purges its cached jobs."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("source", choices=list(CATALOG))
        parser.add_argument(
            "action", choices=[*Source.Mode.values, "pause", "resume", "renew"]
        )

    def handle(self, *args: Any, **opts: Any) -> None:
        try:
            policy(opts["source"], opts["action"])
        except (Source.DoesNotExist, ValueError) as exc:
            raise CommandError("Source not registered or unsupported mode") from exc
