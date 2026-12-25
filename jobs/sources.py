"""Only these source definitions can be used by sync and display."""

from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from .models import Checkpoint, Opportunity, Posting, ReviewCursor, Source
from .partners import PARTNERS
from .stapply import FILES, PROVIDERS, TERMS
from .yubhub import CITIES, FEEDS

LIVE = "himalayas"
DEMO = ("demo-local", "demo-remote")
CATALOG = {
    **PARTNERS,
    **{k: ("Stapply · " + PROVIDERS[v], TERMS) for k, v in FILES.items()},
    **{
        key: ("YubHub · " + CITIES[city], "https://yubhub.co/api/")
        for key, city in FEEDS.items()
    },
    LIVE: ("Himalayas", "https://himalayas.app/terms"),
}


def allowed(source: Source, purpose: str) -> bool:
    if (
        source.key not in CATALOG
        or source.expires_at <= timezone.now()
        or source.reference != CATALOG[source.key][1]
        or source.label != CATALOG[source.key][0]
    ):
        return False
    if source.mode == Source.Mode.TEMPORARY:
        return (
            source.key in DEMO
            and not source.paused
            and purpose in {"read", "entry", "temporary"}
        )
    if source.mode != Source.Mode.STORE:
        return False
    if purpose == "track":
        return source.key in DEMO or source.key in FILES
    if purpose in {"fetch", "commit"}:
        return not source.paused
    return purpose in {"read", "entry"}


def review_interval(key: str) -> timedelta:
    return timedelta(
        days=1 if key == LIVE or key in FEEDS or key in FILES or key in PARTNERS else 30
    )


def register(key: str) -> Source:
    label, reference = CATALOG[key]
    source, _ = Source.objects.get_or_create(
        key=key,
        defaults={
            "label": label,
            "reference": reference,
            "mode": Source.Mode.STORE,
            "expires_at": timezone.now() + review_interval(key),
        },
    )
    return source


@transaction.atomic
def policy(key: str, action: str) -> None:
    source = Source.objects.select_for_update().get(pk=key)
    if action in ("pause", "resume"):
        source.paused = action == "pause"
    elif action == "renew":
        # Explicit review of the same, still valid terms. Never extend cached
        # postings or revive a lapsed/revoked grant.
        if not allowed(source, "fetch"):
            raise ValueError("inactive policy")
        source.expires_at = timezone.now() + review_interval(key)
    elif action in Source.Mode.values:
        if action == "temporary" and key not in DEMO:
            raise ValueError("temporary external fetch is disabled")
        from .retention import record

        record("source", key, source.policy_version)
        source.mode = action
        source.policy_version += 1
        if action != Source.Mode.REVOKED:
            source.expires_at = timezone.now() + review_interval(key)
        ReviewCursor.objects.filter(source=source).delete()
        Checkpoint.objects.filter(source=source).delete()
        Posting.objects.filter(source=source).delete()
        Opportunity.objects.filter(members__isnull=True).delete()
    else:
        raise ValueError("unknown policy")
    source.save()


def prune() -> None:
    now = timezone.now()
    from .lifecycle import signal

    for row in Posting.objects.filter(deadline__lte=now).exclude(status="closed"):
        signal(row, "expired")
    expired, _ = Posting.objects.filter(valid_until__lte=now).delete()
    revoked, _ = Posting.objects.filter(source__expires_at__lte=now).delete()
    ReviewCursor.objects.filter(source__expires_at__lte=now).delete()
    if expired or revoked:
        Opportunity.objects.filter(members__isnull=True).delete()
