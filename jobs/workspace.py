"""Authenticated library, with shared HTML and JSON actions."""

import json
from typing import Any
from uuid import UUID

from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import Http404, HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from .contracts import SearchSpec
from .models import Marker, Posting, SavedSearch, Source
from .retention import record
from .review import review, visible
from .revisions import labels
from .search import Conflict, create, resolve, snapshot
from .sources import allowed, prune

SAVED = "saved-searches"
FAV = "favorites"
KINDS = {"new": "新增", "reopened": "重新开放", "qualified": "新符合"}


def current_spec(
    request: HttpRequest, data: dict[str, Any], editing: bool = False
) -> tuple[str, dict[str, Any]]:
    s = snapshot(request, UUID(str(data["search"])))
    version = data["search_revision" if editing else "revision"]
    if not s.spec or type(version) is not int or version != s.revision:
        raise Conflict
    return s.scope, s.spec.model_dump(mode="json") | {"revision": 1}


def info(p: Posting) -> dict[str, Any]:
    return {
        "job": str(p.pk),
        "title": p.title,
        "company": p.company,
        "source": p.source.label,
        "status": p.status,
        "checked_at": p.checked_at,
    }


def describe(saved: SavedSearch) -> dict[str, Any]:
    events = []
    for n in saved.notices.select_related("posting__source").order_by("-created", "id"):
        if visible(n.posting) and n.posting.status == "open":
            events.append(
                info(n.posting)
                | {
                    "kind": n.kind,
                    "label": KINDS[n.kind],
                    "id": str(n.pk),
                    "read": n.read,
                    "batch": n.batch,
                }
            )
    progress = {
        c.source_id: {
            "name": c.source.label,
            "run": c.run,
            "success": c.success,
            "state": "blocked"
            if c.blocked or c.source.last_error or c.source.paused
            else "ready"
            if c.run
            else "baseline",
        }
        for c in saved.cursors.select_related("source").order_by("source_id")
        if allowed(c.source, "track") and c.version == c.source.policy_version
    }
    spec = SearchSpec.model_validate(saved.spec)
    return {
        "id": str(saved.pk),
        "revision": saved.revision,
        "scope": saved.scope,
        "spec": saved.spec,
        "title": " · ".join(labels(spec).values()) or "组合搜索",
        "events": events,
        "progress": progress,
        "due": saved.due if progress else None,
    }


def marker_info(m: Marker) -> dict[str, Any]:
    return info(m.posting) | {
        "id": str(m.pk),
        "kind": m.kind,
        "label": m.get_kind_display(),
        "state": "saved" if m.kind == "favorite" else "received",
    }


def listing(
    request: HttpRequest, resource: str, pk: UUID | None = None
) -> list[dict[str, Any]]:
    if resource == SAVED:
        saved = SavedSearch.objects.filter(owner_id=request.user.pk).order_by("id")
        return [describe(s) for s in (saved.filter(pk=pk) if pk else saved)]
    marks = (
        Marker.objects.filter(owner_id=request.user.pk)
        .select_related("posting__source")
        .order_by("-created")
    )
    if pk:
        marks = marks.filter(pk=pk)
    return [
        marker_info(m)
        for m in marks
        if (m.kind == "favorite") == (resource == FAV) and visible(m.posting)
    ]


@transaction.atomic
def mutate(
    request: HttpRequest, resource: str, pk: UUID | None, data: dict[str, Any]
) -> tuple[dict[str, Any], int]:
    action = "delete" if request.method == "DELETE" else data.get("action", "create")
    if resource != SAVED:
        if pk and resource == FAV and action == "open":
            mark = get_object_or_404(
                Marker, owner_id=request.user.pk, pk=pk, kind="favorite"
            )
            if not visible(mark.posting) or mark.posting.status != "open":
                raise Http404
            handle = create(
                request,
                "china" if mark.posting.source_id.startswith("stapply-") else "demo",
                None,
            )
            return {"url": f"/s/{handle}/{mark.posting_id}/#detail"}, 200
        if pk and action == "delete":
            m = get_object_or_404(
                Marker.objects.select_for_update(), owner_id=request.user.pk, pk=pk
            )
            if (m.kind == "favorite") != (resource == FAV):
                raise Http404
            record("marker", str(m.pk))
            m.delete()
            return {}, 204
        if pk or action != "create":
            raise ValueError
        kind = "favorite" if resource == FAV else data["kind"]
        if kind not in Marker.Kind.values or (kind == "favorite") != (resource == FAV):
            raise ValueError
        row = resolve(request, UUID(str(data["search"])), UUID(str(data["job"])))
        src = Source.objects.select_for_update().get(pk=row.source_id)
        if not allowed(src, "track"):
            raise PermissionError
        current = get_object_or_404(
            Posting.objects.select_for_update(),
            pk=row.pk,
            source=src,
            status="open",
            version=row.version,
            content_hash=row.content_hash,
        )
        if not visible(current):
            raise PermissionError
        marker, created = Marker.objects.get_or_create(
            owner_id=request.user.pk, posting=current, kind=kind
        )
        return marker_info(marker), 201 if created else 200

    if not pk:
        if action != "create":
            raise ValueError
        scope, spec = current_spec(request, data)
        owner_id = request.user.pk
        if owner_id is None:
            raise PermissionError
        saved = SavedSearch.objects.create(owner_id=owner_id, scope=scope, spec=spec)
    else:
        saved = get_object_or_404(
            SavedSearch.objects.select_for_update(), owner_id=request.user.pk, pk=pk
        )
        if action == "delete":
            record("saved", str(pk), saved.revision)
            saved.delete()
            return {}, 204
        if type(data.get("revision")) is not int or data["revision"] != saved.revision:
            raise Conflict
        if action == "edit":
            saved.scope, saved.spec = current_spec(request, data, True)
            record("saved", str(pk), saved.revision)
            saved.revision += 1
            saved.cursors.all().delete()
            saved.seen.all().delete()
            saved.notices.all().delete()
            saved.save()
        elif action == "read":
            notice = get_object_or_404(saved.notices, pk=UUID(str(data["event"])))
            if not visible(notice.posting):
                raise Http404
            notice.read = True
            notice.save(update_fields=["read"])
            return describe(saved), 200
        elif action == "open":
            handle = create(
                request,
                saved.scope,
                SearchSpec.model_validate(saved.spec),
                remember=request.content_type == "application/x-www-form-urlencoded",
            )
            return {"url": f"/s/{handle}/"}, 200
        elif action != "review":
            raise ValueError
    if not review(saved.pk, saved.revision):
        raise Conflict
    saved.refresh_from_db()
    return describe(saved), 200 if pk else 201


@never_cache
@require_http_methods(["GET", "POST", "DELETE"])
def endpoint(
    request: HttpRequest, resource: str, pk: UUID | None = None
) -> HttpResponse:
    if not request.user.is_authenticated:
        return JsonResponse({"error": "请先登录"}, status=401)
    prune()
    html = (
        request.method == "POST"
        and request.content_type == "application/x-www-form-urlencoded"
    )
    try:
        if request.method == "GET":
            items = listing(request, resource, pk)
            if pk and not items:
                raise Http404
            return JsonResponse(items[0] if pk else {"items": items})
        if html:
            data: dict[str, Any] = request.POST.dict()
            for key in ("revision", "search_revision"):
                if key in data:
                    data[key] = int(data[key])
        else:
            data = json.loads(request.body or b"{}")
        if not isinstance(data, dict):
            raise TypeError
        payload, status = mutate(request, resource, pk, data)
        if html:
            return redirect(payload.get("url", "/library/"))
        return (
            HttpResponse(status=204)
            if status == 204
            else JsonResponse(payload, status=status)
        )
    except Conflict:
        return JsonResponse({"error": "版本已变化，请刷新"}, status=409)
    except PermissionError:
        return JsonResponse({"error": "当前来源只可浏览，请仅保存条件"}, status=403)
    except (KeyError, ValueError, TypeError, RecursionError):
        return JsonResponse({"error": "请检查条件或操作"}, status=422)


@never_cache
@login_required(login_url="/accounts/login/")
@require_http_methods(["GET"])
def library(request: HttpRequest) -> HttpResponse:
    prune()
    searches = listing(request, SAVED)
    kind = request.GET.get("kind", "")
    for saved in searches:
        if kind in KINDS:
            saved["events"] = [e for e in saved["events"] if e["kind"] == kind]
    return render(
        request,
        "jobs/library.html",
        {
            "saved": searches,
            "favorites": listing(request, FAV),
            "feedback": listing(request, "feedback"),
            "library": True,
        },
    )
