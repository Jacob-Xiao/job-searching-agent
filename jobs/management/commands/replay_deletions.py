from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser

from jobs.retention import replay


class Command(BaseCommand):
    help = "Replay the external deletion log before opening an offline restore. Invalidates sessions."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--offline-restore", action="store_true")

    def handle(self, *args: Any, **opts: Any) -> None:
        if not opts["offline_restore"]:
            raise CommandError("offline restoration only")
        replay()
        self.stdout.write("Deletion replay complete")
