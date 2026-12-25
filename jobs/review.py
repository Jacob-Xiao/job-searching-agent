"""Transactional local rechecks. No network or query text in the worker."""

from datetime import timedelta
from uuid import UUID

from django.db import transaction
from django.utils import timezone

from .contracts import SearchSpec
from .models import Notice, Posting, ReviewCursor, SavedSearch, SeenJob, Source, SyncRun
from .search import ranked
from .sources import DEMO, allowed
from .stapply import FILES, admitted


def visible(row: Posting) -> bool:
    return (
        allowed(row.source, "track")
        and row.source.policy_version == row.version
        and row.valid_until > timezone.now()
        and (row.source_id in DEMO or admitted(row))
    )


@transaction.atomic
def review(pk: UUID, version: int, *, scheduled: bool = False) -> bool:
    now = timezone.now()
    saved = (
        SavedSearch.objects.select_for_update()
        .filter(pk=pk, revision=version, owner__is_active=True)
        .first()
    )
    if not saved or (scheduled and (not saved.due or saved.due > now)):
        return False
    keys = (
        list(DEMO)
        if saved.scope == "demo"
        else list(FILES)
        if saved.scope == "china"
        else []
    )
    healthy = {}
    sources = Source.objects.select_for_update().filter(pk__in=keys).order_by("pk")
    tracking = False
    for src in sources:
        if not allowed(src, "track"):
            continue
        tracking = True
        cursor, _ = ReviewCursor.objects.get_or_create(
            saved=saved, source=src, version=src.policy_version
        )
        latest = (
            SyncRun.objects.filter(source=src, version=src.policy_version)
            .order_by("-pk")
            .first()
        )
        if (
            src.paused
            or src.last_error
            or not latest
            or latest.state not in {"ok", "unchanged", "replay"}
            or latest.pk < cursor.run
            or not Posting.objects.filter(
                source=src, version=src.policy_version, valid_until__gt=now
            ).exists()
        ):
            cursor.blocked = True
            cursor.save(update_fields=["blocked"])
            continue
        healthy[src.pk] = (cursor, latest.pk)
    if healthy:
        rows = [
            r
            for r in Posting.objects.filter(
                source_id__in=healthy, status="open", observed__state="ok"
            ).select_related("job", "source")
            if visible(r) and r.job and (not r.deadline or r.deadline > now)
        ]
        records, _ = ranked(rows, SearchSpec.model_validate(saved.spec), now)
        # History follows the original member on split and suppresses duplicate
        # alerts for an additional mirror of an already-known opportunity.
        seen = {s.posting_id: s for s in saved.seen.select_related("posting")}
        existing = {s.posting.job_id for s in seen.values()}
        inserts = []
        updates = []
        notices = []
        for info in records.values():
            row = info["row"]
            members = [p for p, _ in info["members"]]
            state = info["best"].state
            batch = row.job.batch
            before = [seen[m.pk] for m in members if m.pk in seen]
            kind = ""
            if before:
                if batch > max(item.batch for item in before):
                    kind = "reopened"
                elif state == "matches" and all(
                    item.state == "uncertain" for item in before
                ):
                    kind = "qualified"
            elif row.job_id not in existing and any(
                healthy[m.source_id][0].run for m in members
            ):
                kind = "new"
            if kind:
                notices.append(
                    Notice(
                        saved=saved,
                        revision=version,
                        posting=row,
                        opportunity=row.job_id,
                        batch=batch,
                        kind=kind,
                    )
                )
            for member in members:
                item = seen.get(member.pk)
                if item is None:
                    inserts.append(
                        SeenJob(saved=saved, posting=member, batch=batch, state=state)
                    )
                elif item.batch != batch or item.state != state:
                    item.batch = batch
                    item.state = state
                    updates.append(item)
        SeenJob.objects.bulk_create(inserts, batch_size=1000)
        SeenJob.objects.bulk_update(updates, ["batch", "state"], batch_size=500)
        Notice.objects.bulk_create(notices, ignore_conflicts=True)
        for cursor, run_id in healthy.values():
            cursor.success = now
            cursor.run = run_id
            cursor.blocked = False
            cursor.save()
    saved.due = now + timedelta(days=1) if tracking else None
    saved.save(update_fields=["due"])
    return True
