"""A single opted-in detail check, never a scan or a TTL renewal."""

from http.client import HTTPException
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import transaction
from django.utils import timezone

from jobs import himalayas
from jobs.lifecycle import signal
from jobs.models import Posting, Source
from jobs.sources import LIVE, allowed


def check(row: Posting) -> str:
    try:
        response, meta = himalayas.request(
            "/jobs/api" + urlsplit(row.attribution_url).path
        )
    except ValueError as exc:
        if str(exc) in {"HTTP 404", "HTTP 410"}:
            return str(exc)[-3:]
        raise
    job = response.get("job")
    if (
        not isinstance(job, dict)
        or job.get("guid") != row.attribution_url
        or not 0 <= int(meta.get("age") or 0) < 3600
    ):
        raise ValueError("unverifiable response")
    if job.get("isListed") is False:
        return "unlisted"
    if job.get("isClosed") is True:
        return "closed"
    expires = job.get("expiryDate")
    if type(expires) is not int or expires <= 0:
        raise ValueError("invalid expiry")
    if expires <= timezone.now().timestamp():
        return "expired"
    if not himalayas.eligible(job) or job.get("applicationLink") != row.link:
        raise ValueError("scope changed")
    return "verified"


class Command(BaseCommand):
    help = "Verify one unexpired Himalayas posting by local UUID."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("posting", type=UUID)

    def handle(self, *args: Any, **opts: Any) -> None:
        row = (
            Posting.objects.select_related("source")
            .filter(pk=opts["posting"], source_id=LIVE, valid_until__gt=timezone.now())
            .first()
        )
        if (
            not row
            or row.version != row.source.policy_version
            or not allowed(row.source, "fetch")
            or not himalayas.valid_pair(row.attribution_url, row.link)
        ):
            raise CommandError("Posting is not eligible for a detail check")
        try:
            outcome = check(row)
        except (HTTPException, OSError, ValueError, TypeError) as exc:
            raise CommandError("Detail unavailable. State unchanged.") from exc
        with transaction.atomic():
            source = Source.objects.select_for_update().get(pk=LIVE)
            current = (
                Posting.objects.select_for_update()
                .filter(
                    pk=row.pk,
                    version=source.policy_version,
                    observed_id=row.observed_id,
                    valid_until__gt=timezone.now(),
                )
                .first()
            )
            if not current or not allowed(source, "fetch"):
                raise CommandError("Posting changed during check")
            if outcome != "verified":
                signal(current, outcome)
        self.stdout.write(outcome)
