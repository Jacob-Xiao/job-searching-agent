"""Browser bookmarks. Only accept links from an owned search snapshot."""

from typing import Any
from uuid import UUID, uuid4

from django.contrib.auth.models import User
from django.core.cache import cache
from django.db import transaction
from django.db.models import QuerySet
from django.http import Http404, HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from . import history
from .job_details import destination
from .models import Marker, Posting, WebFavorite
from .retention import record
from .review import visible
from .sources import prune


def owned(request: HttpRequest) -> QuerySet[WebFavorite]:
    if request.user.is_authenticated:
        return WebFavorite.objects.filter(owner_id=request.user.pk)
    if digest := history.browser(request):
        return WebFavorite.objects.filter(owner=None, browser=digest)
    return WebFavorite.objects.none()


@transaction.atomic
def merge_on_login(request: HttpRequest, user: User, **kwargs: Any) -> None:
    # Login has already switched request.user. Claim only this browser's links.
    digest = history.browser_digest(request)
    if not digest:
        return
    rows = (
        WebFavorite.objects.select_for_update()
        .filter(owner=None, browser=digest)
        .order_by("url")
    )
    added = 0
    for row in rows:
        _, created = WebFavorite.objects.get_or_create(
            owner=user,
            url=row.url,
            defaults={
                key: getattr(row, key)
                for key in ("title", "company", "location", "created")
            },
        )
        added += int(created)
        # Use a fresh account ID so replay can remove the guest copy from backups.
        record("web_favorite", str(row.pk))
    if rows:
        request.session["favorite_merge"] = [added, len(rows) - added]
        WebFavorite.objects.filter(pk__in=[row.pk for row in rows]).delete()

    sessions, snapshots = history.claim_sessions(digest, user.pk)
    if sessions:
        request.session["history_merge"] = {
            "sessions": sessions,
            "snapshots": snapshots,
            "added": added,
            "duplicates": len(rows) - added,
        }


def undo_key(request: HttpRequest, token: UUID) -> str:
    scope = (
        request.user.pk if request.user.is_authenticated else history.browser(request)
    )
    return f"undo-favorite:{scope}:{token}"


def local_marks(request: HttpRequest) -> list[Marker]:
    if not request.user.is_authenticated:
        return []
    marks = Marker.objects.filter(
        owner_id=request.user.pk, kind="favorite"
    ).select_related("posting__source")
    return [mark for mark in marks if visible(mark.posting)]


def count(request: HttpRequest) -> int:
    return owned(request).count() + len(local_marks(request))


def cards(request: HttpRequest) -> list[dict[str, Any]]:
    rows = []
    for mark in local_marks(request):
        job = mark.posting
        rows.append(
            {
                "kind": "local",
                "id": mark.pk,
                "created": mark.created,
                "title": job.title,
                "company": job.company,
                "source": job.source.label,
                "available": job.status == "open",
                "checked": job.checked_at,
            }
        )
    for item in owned(request):
        link = destination(item.url)
        rows.append(
            {
                "kind": "web",
                "id": item.pk,
                "created": item.created,
                "title": item.title,
                "company": item.company,
                "location": item.location,
                "source": link[0] if link else "原站暂不可用",
                "url": link[1] if link else "",
            }
        )
    return sorted(rows, key=lambda row: row["created"], reverse=True)


def add(request: HttpRequest) -> dict[str, Any]:
    data = request.POST
    session = get_object_or_404(
        history.owned(request).select_for_update(),
        pk=UUID(data["search"]),
    )
    if session.stamp != data["stamp"] or not session.web_snapshot:
        raise ValueError
    for item in session.web_snapshot["items"]:
        if item["url"] == data["url"] and (link := destination(item["url"])):
            mark, _ = WebFavorite.objects.get_or_create(
                owner_id=request.user.pk,
                browser=history.browser(request),
                url=link[1],
                defaults={k: item.get(k, "") for k in ("title", "company", "location")},
            )
            return {"id": mark.pk}
    raise Http404


def remove(request: HttpRequest) -> dict[str, Any]:
    pk = UUID(request.POST["id"])
    kind = request.POST["kind"]
    owner = request.user.pk
    if kind == "web":
        web = get_object_or_404(owned(request).select_for_update(), pk=pk)
        fields = {
            k: getattr(web, k)
            for k in ("url", "title", "company", "location", "created")
        }
        record("web_favorite", str(pk))
        web.delete()
    elif kind == "local" and request.user.is_authenticated:
        mark = get_object_or_404(
            Marker.objects.select_for_update(), owner_id=owner, pk=pk, kind="favorite"
        )
        fields = {"posting_id": mark.posting_id, "created": mark.created}
        record("marker", str(pk))
        mark.delete()
    else:
        raise ValueError
    token = uuid4()
    cache.set(undo_key(request, token), (kind, fields), timeout=60)
    return {"undo": token}


def undo(request: HttpRequest) -> dict[str, Any]:
    owner = request.user.pk
    key = undo_key(request, UUID(request.POST["token"]))
    pending = cache.get(key)
    if not pending or not cache.delete(key):
        raise ValueError
    kind, fields = pending
    if kind == "web":
        web, _ = WebFavorite.objects.get_or_create(
            owner_id=owner,
            browser=history.browser(request),
            url=fields.pop("url"),
            defaults=fields,
        )
        return {"id": web.pk}
    if not request.user.is_authenticated:
        raise Http404
    job = get_object_or_404(
        Posting.objects.select_for_update(), pk=fields["posting_id"]
    )
    if not visible(job):
        raise Http404
    mark, created = Marker.objects.get_or_create(
        owner_id=owner, posting=job, kind="favorite"
    )
    if created:
        Marker.objects.filter(pk=mark.pk).update(created=fields["created"])
    return {"id": mark.pk}


@never_cache
@history.with_browser
@require_http_methods(["GET", "POST"])
def favorites(request: HttpRequest) -> HttpResponse:
    if request.method == "GET":
        prune()
        back = "/"
        search = request.GET.get("search", "")
        if search:
            try:
                session = (
                    history.owned(request).only("id").filter(pk=UUID(search)).first()
                )
                if session:
                    back = session.root + "?channel=web"
            except ValueError:
                pass
        return render(
            request,
            "jobs/favorites.html",
            {
                "stars": True,
                "cards": cards(request),
                "back": back,
                "merge": request.session.pop("favorite_merge", None)
                if request.user.is_authenticated
                else None,
            },
        )
    try:
        with transaction.atomic():
            action = {"add": add, "remove": remove, "undo": undo}[
                request.POST["action"]
            ]
            result = action(request)
    except (KeyError, ValueError):
        return JsonResponse({"error": "操作已失效，请刷新后重试。"}, status=409)
    if request.headers.get("Accept", "").startswith("text/html"):
        return redirect("/library/favorites/")
    return JsonResponse({**result, "total": count(request)})
