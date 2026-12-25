"""Source-only telemetry. Keep no title, URL or user dimensions."""

from typing import Any

from django.utils import timezone

from .facts import Facts
from .matching import UNKNOWN, size
from .models import Posting, Source, SyncRun
from .sources import allowed


def missing(run: SyncRun) -> dict[str, float]:
    counts = dict.fromkeys(("experience", "profile", "salary", "mode"), 0)
    for f in (
        Posting.objects.filter(observed=run).values_list("facts", flat=True).iterator()
    ):
        vs = f.get("variants", [])
        counts["experience"] += int(bool(f.get("experience")))
        counts["profile"] += int(
            bool(f.get("profile")) and size(Facts.model_validate(f), 1) != UNKNOWN
        )
        counts["mode"] += int(
            any(v.get("mode") in {"onsite", "remote", "hybrid"} for v in vs)
        )
        counts["salary"] += int(
            any(
                (v.get("salary") or {}).get("low")
                or (v.get("salary") or {}).get("high")
                for v in vs
            )
        )
    return {k: round(100 * (1 - v / run.count), 3) for k, v in counts.items()}


def describe(src: Source) -> dict[str, Any]:
    runs = list(
        SyncRun.objects.filter(
            source=src, version=src.policy_version, finished__isnull=False
        ).order_by("-finished", "-pk")[:20]
    )
    alerts = []
    if len(runs) >= 2 and all(r.state == "failed" for r in runs[:2]):
        alerts.append("two_failures")
    good = [r for r in runs if r.state == "ok" and r.quality.get("missing")]
    metrics = {}
    if good:
        last = good[0]
        metrics = last.quality["missing"]
        before = next(
            (
                r
                for r in good[1:]
                if r.scope == last.scope and r.authoritative == last.authoritative
            ),
            None,
        )
        if before:
            for k, v in metrics.items():
                if v - before.quality["missing"].get(k, 100) >= 20:
                    alerts.append("missing:" + k)
    received = sum(r.quality.get("received", 0) for r in good)
    return {
        "key": src.key,
        "allowed": allowed(src, "read"),
        "paused": src.paused,
        "checked": src.checked_at,
        "valid": Posting.objects.filter(
            source=src,
            version=src.policy_version,
            status="open",
            valid_until__gt=timezone.now(),
        ).count()
        if allowed(src, "read")
        else 0,
        "runs": len(runs),
        "successful": sum(r.state in {"ok", "replay", "unchanged"} for r in runs),
        "limited": sum(r.error == "HTTP429" for r in runs),
        "expired_cache": sum(r.error == "expired_cache" for r in runs),
        "parse_or_schema_failures": sum(
            r.error in {"ValidationError", "TypeError", "ValueError", "JSONDecodeError"}
            for r in runs
        ),
        "duplicate_ratio": round(1 - sum(r.count for r in good) / received, 5)
        if received
        else None,
        "missing_pct": metrics,
        "alerts": alerts,
    }
