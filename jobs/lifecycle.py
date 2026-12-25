"""One source lock per write. Only terminal, trusted snapshots count absences."""

import hashlib
import json
from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID

from django.db import transaction
from django.utils import timezone

from . import openjobdata
from .facts import Facts
from .himalayas import valid_pair
from .models import Checkpoint, MergeLog, Opportunity, Posting, Source, SyncRun
from .partners import PARTNERS, reviewed
from .sources import DEMO, LIVE, allowed
from .stapply import FILES, admitted
from .yubhub import FEEDS, safe_apply

LEASE = timedelta(minutes=3)


@dataclass
class Page:
    rows: list[Posting]
    cursor: str = ""
    snapshot: str = ""
    unchanged: bool = False


@transaction.atomic
def begin(
    source: Source, scope: str, authoritative: bool, *, resume: bool = False
) -> SyncRun:
    src = Source.objects.select_for_update().get(pk=source.pk)
    if not allowed(src, "fetch") or source.policy_version != src.policy_version:
        raise PermissionError
    if authoritative and not (
        (src.key in DEMO and scope == "all")
        or (src.key == openjobdata.KEY and scope == openjobdata.SCOPE)
    ):
        raise PermissionError
    if not scope or len(scope) > 100:
        raise ValueError("invalid scope")
    cp, _ = Checkpoint.objects.get_or_create(
        source=src, scope=scope, authoritative=authoritative
    )
    if cp.lease_until and cp.lease_until > timezone.now():
        raise ValueError("active lease")
    old = SyncRun.objects.filter(
        source=src,
        scope=scope,
        authoritative=authoritative,
        generation=cp.generation,
        version=src.policy_version,
        state__in=["pending", "failed"],
    ).last()
    cp.generation += 1
    cp.lease_until = timezone.now() + LEASE
    cp.save()
    if resume and old and old.cursors:
        old.generation = cp.generation
        old.state = "pending"
        old.finished = None
        old.error = ""
        old.save()
        return old
    if old and old.state == "pending":
        old.state = "abandoned"
        old.finished = timezone.now()
        old.save()
    return SyncRun.objects.create(
        source=src,
        scope=scope,
        authoritative=authoritative,
        version=src.policy_version,
        generation=cp.generation,
    )


def identity(f: Facts) -> str | None:
    # IDs must be canonical identifiers supplied by the trusted adapter, not names.
    if not f.entity or not f.requisition:
        return None
    return hashlib.sha256(
        json.dumps([f.entity, f.requisition, f.department]).encode()
    ).hexdigest()


def close_if_last(job_id: UUID | None) -> None:
    if job_id:
        job = Opportunity.objects.select_for_update().get(pk=job_id)
        if job.members.exists() and not job.members.exclude(status="closed").exists():
            job.closed = True
            job.save(update_fields=["closed"])


@transaction.atomic
def signal(row: Posting, event: str) -> None:
    if event not in {"404", "410", "unlisted", "closed", "expired", "missing"}:
        raise ValueError("unknown event")
    record = Posting.objects.select_for_update().get(pk=row.pk)
    if record.status == "closed":
        return
    record.status = "quarantine" if event == "404" else "closed"
    record.save(update_fields=["status"])
    if record.status == "closed":
        close_if_last(record.job_id)


@transaction.atomic
def split(row: Posting) -> None:
    record = Posting.objects.select_for_update().get(pk=row.pk)
    previous = record.job_id
    if previous is None or record.separate:
        return
    old = Opportunity.objects.select_for_update().get(pk=previous)
    new_job = Opportunity.objects.create(
        batch=old.batch, closed=record.status == "closed"
    )
    record.job = new_job
    record.separate = True
    record.save(update_fields=["job", "separate"])
    MergeLog.objects.create(
        posting=record, previous=previous, target=new_job.pk, reason="manual split"
    )
    close_if_last(previous)


def save_row(run: SyncRun, source: Source, row: Posting) -> None:
    if (
        not row.external_id
        or row.source_id != source.pk
        or row.version != run.version
        or row.valid_until <= timezone.now()
        or row.valid_until > source.expires_at
        or (
            source.key in FEEDS
            and (
                not safe_apply(row.link) or row.attribution_url != "https://yubhub.co/"
            )
        )
        or (source.key in PARTNERS and not reviewed(row))
        or (source.key in FILES and not admitted(row))
        or (source.key == LIVE and not valid_pair(row.attribution_url, row.link))
    ):
        raise ValueError("invalid record")
    facts = Facts.model_validate(row.facts)
    signature = identity(facts)
    payload = facts.model_dump(exclude_none=True)
    attrs = {
        "title": row.title,
        "company": row.company,
        "city": row.city,
        "remote": row.remote,
        "skills": row.skills,
        "facts": payload,
        "link": row.link,
        "attribution_url": row.attribution_url,
    }
    digest = hashlib.sha256(json.dumps(attrs, sort_keys=True).encode()).hexdigest()
    old = (
        Posting.objects.select_for_update()
        .filter(source=source, external_id=row.external_id)
        .first()
    )
    # Generation fences operate within one scope. A newer observation in
    # another slice of the same source must also win.
    if old and old.observed_id and old.observed_id > run.pk:
        raise ValueError("newer observation")
    if old and old.observed_id == run.pk:
        if old.content_hash != digest:
            raise ValueError("conflicting duplicate")
        return
    previous = old.job_id if old else None
    if old and old.job is not None and (old.separate or old.job.identity == signature):
        job = Opportunity.objects.select_for_update().get(pk=old.job.pk)
    elif signature:
        job, _ = Opportunity.objects.select_for_update().get_or_create(
            identity=signature
        )
    else:
        job = Opportunity.objects.create()
    expired = bool(row.deadline and row.deadline <= timezone.now())
    if job.closed and not expired:
        job.batch += 1
        job.closed = False
        job.save(update_fields=["batch", "closed"])
    obj = old or Posting(pk=row.pk, source=source, external_id=row.external_id)
    fields = [
        "job",
        "version",
        "observed",
        "checked_at",
        "valid_until",
        "deadline",
        "status",
        "misses",
        "scope",
    ]
    if not old or old.content_hash != digest:
        for name, value in attrs.items():
            setattr(obj, name, value)
        obj.content_hash = digest
        fields.extend([*attrs, "content_hash"])
    obj.job = job
    obj.version = run.version
    obj.observed = run
    obj.checked_at = row.checked_at
    obj.valid_until = row.valid_until
    obj.deadline = row.deadline
    obj.status = "closed" if expired else "open"
    obj.misses = 0
    if run.authoritative:
        obj.scope = run.scope
    obj.save(update_fields=fields if old else None)
    if previous != job.pk and (previous or signature):
        MergeLog.objects.create(
            posting=obj,
            previous=previous,
            target=job.pk,
            reason="entity + requisition + department / m2",
        )
    if previous and previous != job.pk:
        close_if_last(previous)
    if expired:
        close_if_last(job.pk)


@transaction.atomic
def apply_page(handle: SyncRun, page: Page) -> None:
    src = Source.objects.select_for_update().get(pk=handle.source_id)
    if (
        not allowed(src, "commit")
        or src.policy_version != handle.version
        or not handle.generation
    ):
        raise PermissionError
    cp = Checkpoint.objects.select_for_update().get(
        source=src, scope=handle.scope, authoritative=handle.authoritative
    )
    run = SyncRun.objects.select_for_update().get(pk=handle.pk)
    if (
        handle.generation != cp.generation
        or run.generation != cp.generation
        or run.state != "pending"
        or not cp.lease_until
        or cp.lease_until <= timezone.now()
        or run.pages != handle.pages
    ):
        raise PermissionError
    if src.key == openjobdata.KEY:
        if (
            not run.authoritative
            or run.scope != openjobdata.SCOPE
            or page.cursor
            or page.unchanged
            or page.snapshot not in openjobdata.EDITIONS
        ):
            raise ValueError("untrusted edition")
        order = list(openjobdata.EDITIONS)
        if order.index(page.snapshot) != (
            order.index(cp.latest.snapshot) + 1 if cp.latest else 0
        ):
            raise ValueError("nonconsecutive edition")
        keys = "".join(sorted(p.external_id for p in page.rows))
        if (
            hashlib.sha256(keys.encode()).hexdigest()
            != openjobdata.MEMBERS[page.snapshot]
        ):
            raise ValueError("incomplete membership")
        if any(
            p.facts.get("paths", {}).get("edition") != page.snapshot for p in page.rows
        ):
            raise ValueError("mixed editions")
    if page.unchanged:
        if (
            run.pages
            or page.rows
            or page.cursor
            or cp.latest is None
            or cp.latest.snapshot != page.snapshot
        ):
            raise ValueError("invalid 304")
        run.state = "unchanged"
    elif (
        run.authoritative
        and page.snapshot
        and SyncRun.objects.filter(
            source=src,
            scope=run.scope,
            complete=True,
            version=run.version,
            snapshot=page.snapshot,
        ).exists()
    ):
        # A replay must not reset misses, undo a closure or count as a new poll.
        if run.pages or page.cursor:
            raise ValueError("snapshot already processed")
        run.state = "replay"
    else:
        if not page.rows:
            raise ValueError("empty page")
        if page.cursor and (
            page.cursor in run.cursors or run.pages >= 99 or len(page.cursor) > 256
        ):
            raise ValueError("cursor loop or truncation")
        for row in page.rows:
            save_row(run, src, row)
        if src.key == openjobdata.KEY:
            # Keep the receipt for all rows. A failed host sample needs per-entry clearance.
            hidden = [
                row.external_id for row in page.rows if not openjobdata.can_show(row)
            ]
            Posting.objects.filter(observed=run, external_id__in=hidden).update(
                status="quarantine"
            )
            run.quality["quarantined"] = len(hidden)
        run.pages += 1
        count = Posting.objects.filter(observed=run).count()
        if count <= run.count:
            raise ValueError("empty or repeated page")
        run.quality["received"] = run.quality.get("received", 0) + len(page.rows)
        run.count = count
        if page.cursor:
            run.cursors = [*run.cursors, page.cursor]
            cp.lease_until = timezone.now() + LEASE
            cp.save()
            run.save()
            handle.refresh_from_db()
            return
        if run.authoritative:
            if (
                not page.snapshot
                or len(page.snapshot) > 128
                or (cp.latest is not None and 2 * count < cp.latest.count)
            ):
                raise ValueError("untrusted total or missing snapshot")
            run.snapshot = page.snapshot
            run.complete = True
            cp.latest = run
            missing = (
                Posting.objects.select_for_update()
                .filter(source=src, scope=run.scope, status="open")
                .exclude(observed=run)
            )
            # A publisher's active index cannot establish employer closure.
            for item in missing if src.key != openjobdata.KEY else []:
                item.misses += 1
                item.save(update_fields=["misses"])
                if item.misses >= 2:
                    signal(item, "missing")
        from .health import missing as missing_fields

        run.quality["missing"] = missing_fields(run)
        run.state = "ok"
    run.finished = timezone.now()
    run.save()
    cp.lease_until = None
    cp.save()
    src.checked_at = run.finished
    src.last_error = ""
    src.save(update_fields=["checked_at", "last_error"])
    handle.refresh_from_db()


@transaction.atomic
def fail(handle: SyncRun, exc: Exception) -> None:
    src = Source.objects.select_for_update().get(pk=handle.source_id)
    cp = (
        Checkpoint.objects.select_for_update()
        .filter(
            source=src,
            scope=handle.scope,
            authoritative=handle.authoritative,
            generation=handle.generation,
        )
        .first()
    )
    if cp and src.policy_version == handle.version:
        code = {"HTTP 429": "HTTP429", "stale response": "expired_cache"}.get(
            str(exc), type(exc).__name__[:40]
        )
        if not SyncRun.objects.filter(
            pk=handle.pk, generation=handle.generation, state="pending"
        ).update(state="failed", error=code, finished=timezone.now()):
            return
        cp.lease_until = None
        cp.save()
        src.last_error = code
        if isinstance(exc, PermissionError):
            src.paused = True
        src.save(update_fields=["paused", "last_error"])
