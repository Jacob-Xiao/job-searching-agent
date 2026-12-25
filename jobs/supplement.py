"""One fixed public slice per request. Completion never mutates the live snapshot."""

from concurrent.futures import ThreadPoolExecutor, TimeoutError
from http.client import HTTPException

from django.core.cache import cache
from django.db import DatabaseError, close_old_connections, connections

from .ingestion import sync
from .models import Source
from .sources import LIVE
from .yubhub import FEEDS

POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="job-preview")


def worker(key: str) -> str:
    close_old_connections()
    try:
        return "partial" if sync(key) else "skipped"
    except (
        ValueError,
        OSError,
        DatabaseError,
        HTTPException,
        TypeError,
        OverflowError,
    ):
        return "failed"
    finally:
        connections.close_all()


def fetch_slice(scope: str) -> str:
    if scope not in ("live", "china"):
        return "disabled"
    keys = [LIVE] if scope == "live" else list(FEEDS)
    ready = (
        Source.objects.filter(pk__in=keys, paused=False, mode="store")
        .order_by("checked_at", "key")
        .first()
    )
    if not ready:
        return "uncovered"
    if not cache.add("supplement-rate:" + scope, True, timeout=60):
        return "limited"
    future = POOL.submit(worker, ready.pk)
    try:
        return future.result(timeout=6.0)
    except TimeoutError:
        future.cancel()
        return "timeout"
