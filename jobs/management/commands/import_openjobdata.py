from typing import Any

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from jobs.lifecycle import Page, apply_page, begin, fail
from jobs.models import Checkpoint, Posting, Source
from jobs.openjobdata import EDITIONS, KEY, SCOPE, read_edition
from jobs.sources import allowed, prune, register

# A second direct check resolved to the employer index. A missing ID alone is insufficient.
REDIRECTED = {"79bdf12fc626abe9e05af359c73db0bd950dfdd25002f2bdd756c406dc728bd0"}


def quarantine_redirects(src: Source) -> None:
    Posting.objects.filter(
        source=src,
        version=src.policy_version,
        status="open",
        external_id__in=REDIRECTED,
    ).update(status="quarantine")


def ingest() -> list[int]:
    prune()
    src = register(KEY)
    if not allowed(src, "fetch"):
        raise PermissionError("inactive source")
    cp = (
        Checkpoint.objects.filter(source=src, scope=SCOPE, authoritative=True)
        .select_related("latest")
        .first()
    )
    order = list(EDITIONS)
    start = order.index(cp.latest.snapshot) + 1 if cp and cp.latest else 0
    counts = []
    quarantine_redirects(src)
    for rev in order[start:]:
        run = begin(src, SCOPE, True)
        try:
            rows, _ = read_edition(src, rev)
            with transaction.atomic():
                apply_page(run, Page(rows, snapshot=rev))
                quarantine_redirects(src)
            counts.append(run.count)
        except Exception as exc:
            fail(run, exc)
            raise
    return counts


class Command(BaseCommand):
    help = "Commit verified OpenJobData editions in publication order. Never replay older releases."

    def handle(self, *args: Any, **options: Any) -> None:
        try:
            counts = ingest()
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise CommandError(type(exc).__name__) from exc
        self.stdout.write(str(counts) if counts else "already current")
