from time import sleep
from typing import Any

from django.core.management.base import BaseCommand, CommandParser
from django.utils import timezone

from jobs.models import SavedSearch
from jobs.review import review
from jobs.sources import prune


class Command(BaseCommand):
    help = "Process due saved searches once against the permitted local catalog."

    def add_arguments(self, parser: CommandParser) -> None:
        group = parser.add_mutually_exclusive_group()
        group.add_argument("--dry-run", action="store_true")
        group.add_argument("--watch", action="store_true")

    def handle(self, *args: Any, **opts: Any) -> None:
        while True:
            self.process(opts["dry_run"])
            if not opts["watch"]:
                return
            sleep(300)

    def process(self, dry_run: bool) -> None:
        due = SavedSearch.objects.filter(
            due__lte=timezone.now(), owner__is_active=True
        ).values_list("pk", "revision")
        if dry_run:
            self.stdout.write(f"due={due.count()}")
            return
        prune()
        done = sum(review(pk, v, scheduled=True) for pk, v in due.iterator())
        self.stdout.write(f"reviewed={done}")
