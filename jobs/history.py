"""Persistent UI sessions and public web result snapshots."""

import hashlib
import re
import secrets
from collections.abc import Callable
from functools import wraps
from typing import TYPE_CHECKING, Any
from uuid import UUID

from django.db.models import QuerySet
from django.http import HttpRequest, HttpResponse

from .job_details import destination
from .models import SearchSession
from .retention import record_many
from .revisions import labels

if TYPE_CHECKING:
    from .search import Snapshot


COOKIE = "jsa_history"


def with_browser(
    view: Callable[..., HttpResponse],
) -> Callable[..., HttpResponse]:
    # A separate opaque browser credential does not extend the login session.
    @wraps(view)
    def wrapped(request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
        if request.user.is_authenticated or re.fullmatch(
            r"[0-9a-f]{64}", request.COOKIES.get(COOKIE, "")
        ):
            return view(request, *args, **kwargs)
        key = secrets.token_hex(32)
        request.COOKIES[COOKIE] = key
        response = view(request, *args, **kwargs)
        response.set_cookie(
            COOKIE,
            key,
            max_age=365 * 86400,
            httponly=True,
            secure=request.is_secure(),
            samesite="Lax",
        )
        return response

    return wrapped


def browser_digest(request: HttpRequest) -> str:
    key = request.COOKIES.get(COOKIE, "")
    if not re.fullmatch(r"[0-9a-f]{64}", key):
        return ""
    return hashlib.sha256(key.encode()).hexdigest()


def browser(request: HttpRequest) -> str:
    return "" if request.user.is_authenticated else browser_digest(request)


def owned(request: HttpRequest) -> QuerySet[SearchSession]:
    if request.user.is_authenticated:
        return SearchSession.objects.filter(owner_id=request.user.pk)
    if key := browser(request):
        return SearchSession.objects.filter(owner=None, browser=key)
    return SearchSession.objects.none()


def claim_sessions(digest: str, owner_id: int) -> tuple[int, int]:
    """Transfer each row in place inside the login transaction, regardless of title."""
    guest = SearchSession.objects.filter(owner=None, browser=digest)
    rows = list(guest.select_for_update().order_by("id").values_list("id", "web_at"))
    if not rows:
        return 0, 0
    ids = [pk for pk, _ in rows]
    guest.filter(pk__in=ids).update(owner_id=owner_id, browser="")
    record_many([("claimed_session", str(pk), 0) for pk in ids])
    return len(ids), sum(at is not None for _, at in rows)


def sidebar(request: HttpRequest) -> dict[str, Any]:
    from .favorites import count

    merge = (
        request.session.pop("history_merge", None)
        if request.user.is_authenticated
        else None
    )
    if merge:
        request.session.pop("favorite_merge", None)
    return {
        "history_merge": merge,
        "sessions": owned(request).only("title", "name", "created", "web_at"),
        "favorite_count": count(request),
    }


def web_snapshot(web: dict[str, Any] | None) -> dict[str, Any] | None:
    """Keep only public result fields and canonical single-job links."""
    if not web or web["status"] not in ("ready", "empty"):
        return None
    result: dict[str, Any] = {
        key: web[key] for key in ("status", "semantic") if key in web
    }
    items = []
    for job in web["items"]:
        if not (link := destination(job["url"])):
            continue
        fields = ("title", "source", "location", "page_date", "verified", "company")
        item = {key: job[key] for key in fields if key in job}
        item["url"] = link[1]
        item["alternatives"] = [
            {"source": alt["source"], "url": other[1]}
            for alt in job.get("alternatives", [])
            if (other := destination(alt["url"]))
        ]
        items.append(item)
    if not items and web["status"] == "ready":
        return None
    result["items"] = items
    stats = ("name", "state", "returned", "attempted", "shown", "verified", "reasons")
    result["platforms"] = [
        {key: site[key] for key in stats if key in site}
        for site in web.get("platforms", [])
    ]
    return result


def values(state: "Snapshot") -> dict[str, Any]:
    web = web_snapshot(state.web)
    fields = labels(state.spec)
    location = fields.get("work_options_any", "").replace("/", "或")
    title = location + fields.get("role_any", "")
    if not title:
        title = next(
            iter(fields.values()), "全部岗位" if not state.spec else "组合搜索"
        )
    return {
        "title": title[:200],
        "spec": state.spec.model_dump(mode="json") if state.spec else None,
        "undo": [q.model_dump(mode="json") if q else None for q in state.history],
        "revision": state.revision,
        "stamp": state.stamp,
        "web_snapshot": web,
        "web_at": state.web_at if web else None,
        "online": state.expired_web
        or bool(state.web and state.web.get("status") != "disabled"),
    }


def remember(request: HttpRequest, handle: UUID, state: "Snapshot") -> None:
    SearchSession.objects.create(
        pk=handle,
        owner_id=request.user.pk,
        browser=browser(request),
        scope=state.scope,
        **values(state),
    )
