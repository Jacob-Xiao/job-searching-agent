import json
import uuid
from typing import Any

from django.core.cache import cache
from django.db import transaction
from django.http import (
    Http404,
    HttpRequest,
    HttpResponse,
    HttpResponseRedirect,
    JsonResponse,
)
from django.shortcuts import get_object_or_404, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from . import favorites, history
from .contracts import CITIES, ROLES, SKILLS, SearchSpec, parse, public_spec
from .deepseek import enabled as deepseek_enabled
from .deepseek import private_text
from .mainland import DOMESTIC, EMPLOYERS, PUBLIC
from .matching import evaluate
from .models import AgentTask, Marker, SavedSearch
from .natural import Clarify
from .partners import PARTNERS
from .retention import record
from .revisions import edit, labels
from .search import (
    Conflict,
    card,
    change,
    create,
    lookup,
    resolve,
    result,
    snapshot,
    token,
)
from .search_ui import page_context
from .sources import LIVE
from .stapply import FILES
from .web_jobs import enabled as web_enabled
from .yubhub import FEEDS

ERROR = "条件不完整或存在冲突，请核对职位、地点、金额与经验，或使用组合筛选。"
DEFAULT_SCOPE = "china"


def read_input(request: HttpRequest) -> tuple[str, SearchSpec, bool]:
    data = json.loads(request.body)
    if not isinstance(data, dict):
        raise TypeError
    scope = data.pop("scope", DEFAULT_SCOPE)
    if scope not in ("live", "china", DEFAULT_SCOPE):
        raise ValueError
    text = data.get("text")
    return (
        scope,
        parse(data, interactive=True),
        isinstance(text, str) and not private_text(text),
    )


def invalid(exc: Exception) -> JsonResponse:
    items = exc.items if isinstance(exc, Clarify) else [ERROR]
    return JsonResponse({"error": " ".join(items), "clarifications": items}, status=422)


def stale(request: HttpRequest, handle: uuid.UUID) -> JsonResponse:
    return JsonResponse(
        {
            "error": "条件或快照已变化，请刷新。",
            "revision": snapshot(request, handle).revision,
        },
        status=409,
    )


@never_cache
@require_POST
def intent(request: HttpRequest) -> JsonResponse:
    try:
        raw = json.loads(request.body)
        if isinstance(raw, dict) and "search" in raw:
            handle = uuid.UUID(str(raw.pop("search")))
            state = snapshot(request, handle)
            if (
                raw.get("base_revision") != state.revision
                or type(raw["base_revision"]) is not int
            ):
                return stale(request, handle)
            proposal = edit(state.spec, raw | {"action": "edit"})
            if not proposal:
                raise ValueError
            spec = proposal.model_copy(update={"revision": state.revision + 1})
            scope = state.scope
        else:
            scope, spec, _ = read_input(request)
        fields = labels(spec)
        return JsonResponse(
            {
                "scope": scope,
                "spec": public_spec(spec),
                "clarifications": [],
                "evidence": fields,
            }
        )
    except (KeyError, TypeError, ValueError, RecursionError) as exc:
        return invalid(exc)


@never_cache
@require_POST
def start(request: HttpRequest) -> JsonResponse:
    try:
        scope, spec, online = read_input(request)
        handle = create(request, scope, spec, online=online)
    except (ValueError, TypeError, RecursionError) as exc:
        return invalid(exc)
    return JsonResponse(result(request, handle))


@never_cache
@require_http_methods(["GET", "POST"])
def search_api(request: HttpRequest, handle: uuid.UUID) -> JsonResponse:
    try:
        if request.method == "GET":
            return JsonResponse(result(request, handle))
        body = json.loads(request.body)
        if not isinstance(body, dict):
            raise TypeError
        return JsonResponse(change(request, handle, body))
    except Conflict:
        return stale(request, handle)
    except (KeyError, ValueError, TypeError, RecursionError) as exc:
        return invalid(exc)


@never_cache
@require_GET
def detail(request: HttpRequest, job_id: uuid.UUID) -> JsonResponse:
    try:
        handle = uuid.UUID(request.GET.get("search", ""))
    except ValueError:
        raise Http404 from None
    job = resolve(request, handle, job_id)
    _, spec = lookup(request, handle)
    from .ranking import rank

    decision = evaluate(job, spec)
    return JsonResponse(
        card(job, handle, decision)
        | {
            "favorite": request.user.is_authenticated
            and Marker.objects.filter(
                owner_id=request.user.pk, posting=job, kind="favorite"
            ).exists()
        }
        | rank(job, decision, spec, snapshot(request, handle).at)
    )


@never_cache
@require_GET
def entry(request: HttpRequest, handle: uuid.UUID, job_id: uuid.UUID) -> HttpResponse:
    job = resolve(request, handle, job_id)
    if (
        job.source_id == LIVE
        or job.source_id in FEEDS
        or job.source_id in FILES
        or job.source_id in PARTNERS
    ):
        return HttpResponseRedirect(job.link)
    _, spec = lookup(request, handle)
    return render(
        request, "jobs/example.html", {"job": card(job, handle, evaluate(job, spec))}
    )


def _form_context(request: HttpRequest, scope: str) -> dict[str, Any]:
    return {
        "cities": CITIES,
        "skills": SKILLS,
        "base": {"china": "/china/", "live": "/live/"}.get(scope, "/"),
        "form_values": request.POST if request.POST.get("mode") == "form" else {},
        "live": scope in ("china", "live"),
        "china": scope == "china",
        "deepseek": deepseek_enabled(),
        "online": scope == "china" and web_enabled(),
    }


def form_spec(request: HttpRequest) -> SearchSpec:
    if request.POST.get("mode") != "form":
        return parse({"text": request.POST.get("q", "")}, interactive=True)
    must: dict[str, Any] = {}
    title = request.POST.get("role", "").strip()
    location = request.POST.get("city", "")
    skill = request.POST.get("skill", "")
    if title:
        must["role_any"] = [
            next((k for k, v in ROLES.items() if title.casefold() in v), title)
        ]
    if location:
        must["work_options_any"] = [
            {"remote": True} if location == "remote" else {"city_any": [location]}
        ]
    if skill:
        must["skills_all"] = [skill]
    if amount := request.POST.get("pay"):
        must["salary"] = {
            "currency": "CNY",
            "period": "month",
            "basis": "base",
            "min": int(amount),
        }
    if floor := request.POST.get("employees"):
        must["employee_min"] = int(floor)
    if years := request.POST.get("years"):
        must["experience"] = {
            "scope": "general",
            "min_months": int(years) * 12,
            "max_months": 60,
        }
    return parse({"spec": {"must": must}})


def clarify_request(request: HttpRequest) -> dict[str, Any]:
    args: dict[str, Any] = {
        "base_revision": int(request.POST["revision"]),
        "action": request.POST["action"],
    }
    for k in ("text", "field", "value"):
        if k in request.POST:
            args[k] = request.POST[k]
    if args.get("field") == "check_declared_experience":
        args["value"] = args["value"] == "true"
    return args


@never_cache
@require_POST
@transaction.atomic
def manage_session(request: HttpRequest, handle: uuid.UUID) -> JsonResponse:
    owned = history.owned(request)
    item = get_object_or_404(owned.select_for_update(), pk=handle)
    action = request.POST.get("action")
    if action == "rename":
        name = request.POST.get("name", "").strip()
        if not name or len(name) > 40 or not name.isprintable():
            return JsonResponse({"error": "请输入 1 至 40 个可见字符。"}, status=422)
        item.name = name
        item.save(update_fields=["name"])
        return JsonResponse({"name": name})
    if action == "delete":
        record("session", str(handle))
        item.delete()
        cache.delete(token(request, handle))
        remaining = owned.first()
        return JsonResponse({"next": remaining.root if remaining else "/"})
    return JsonResponse({"error": "不支持的操作。"}, status=422)


@never_cache
@require_http_methods(["GET", "POST"])
@history.with_browser
def home(
    request: HttpRequest,
    handle: uuid.UUID | None = None,
    job_id: uuid.UUID | None = None,
) -> HttpResponse:
    if handle and not job_id and AgentTask.objects.filter(pk=handle).exists():
        from .agent.views import endpoint
        return endpoint(request, handle)
    spec: SearchSpec | None
    error = ""
    preview = None
    status = 200
    original = ""
    if handle is None:
        scope = {"/live/": "live", "/china/": "china"}.get(request.path, DEFAULT_SCOPE)
        if request.method == "POST":
            original = request.POST.get("q", "")
            try:
                spec = form_spec(request)
            except ValueError as exc:
                error = str(exc) if isinstance(exc, Clarify) else ERROR
                return render(
                    request,
                    "jobs/home.html",
                    _form_context(request, scope)
                    | {"start_page": True, "error": error, "original": original},
                    status=422,
                )
            else:
                online = request.POST.get("mode") != "form" and not private_text(
                    original
                )
                handle = create(
                    request,
                    scope,
                    spec,
                    online=online,
                    remember=True,
                )
                return HttpResponseRedirect(f"/s/{handle}/")
        handle = create(request, scope, None)
    elif request.method == "POST":
        try:
            op = clarify_request(request)
            answer = change(request, handle, op)
            if op["action"] == "preview":
                preview = answer
            else:
                return HttpResponseRedirect(f"/s/{handle}/")
        except Conflict:
            error = "条件已变化，请刷新后重试。"
            status = 409
        except (KeyError, ValueError, TypeError) as exc:
            error = str(exc) if isinstance(exc, Clarify) else ERROR
            status = 422
    scope, spec = lookup(request, handle)
    try:
        data = result(request, handle, job_id=job_id, for_page=True)
    except Conflict:
        data = result(request, handle, first=True, for_page=True)
        error = "原分页已失效，已返回当前快照的第一页。"
        status = 409
    items = data["matches"] + data["uncertain"]
    web_items = (data["web"] or {}).get("items", [])
    data["web_cards"] = web_items
    if data["persistent"] and web_items:
        saved_links = dict(
            favorites.owned(request)
            .filter(
                url__in=[item["url"] for item in web_items],
            )
            .values_list("url", "id")
        )
        data["web_cards"] = [
            {**item, "bookmark": saved_links.get(item["url"])} for item in web_items
        ]
    if request.user.is_authenticated:
        choices = SavedSearch.objects.filter(owner_id=request.user.pk, scope=scope)
        data["saved_choices"] = [
            (
                s.pk,
                s.revision,
                " · ".join(labels(SearchSpec.model_validate(s.spec)).values()),
            )
            for s in choices
        ]
    selected = next((x for x in items if not job_id or x["id"] == str(job_id)), None)
    if job_id and not selected:
        raise Http404
    root = f"/s/{handle}/"
    fields = labels(spec)
    preferences = []
    exclusions = []
    if spec:
        for p in spec.prefer:
            if p.field == "employee_count":
                preferences.append(f"至少 {p.min} 人")
            elif p.field == "skill":
                preferences.append(p.value)
            else:
                preferences.append(f"{p.value.currency} {p.value.min}/{p.value.period}")
        exclusions = [
            {
                "outsourced": "外包用工",
                "dispatch": "劳务派遣",
                "onsite_vendor": "外驻",
            }.get(x.value, x.value)
            for x in spec.exclude
        ]
    data.update(
        **_form_context(request, scope),
        selected=selected,
        labels=list(fields.values()),
        fields=fields,
        preview=preview,
        root=root,
        error=error,
        original=original,
        preferences=preferences,
        exclusions=exclusions,
        query=spec,
        previous=root + "?cursor=" + data["previous_cursor"]
        if data["previous_cursor"]
        else "",
        following=root + "?cursor=" + data["next_cursor"]
        if data["next_cursor"]
        else "",
    )
    if error and not spec:
        data.update(matches=[], uncertain=[], total=0, selected=None, status="invalid")
    data.update(
        start_page=not spec
        and (
            request.path == "/"
            or (request.path == "/live/" and request.GET.get("new") == "1")
            or bool(error)
        ),
        follow_text=request.POST.get("text", "") if error else "",
    )
    data.update(page_context(data, spec))
    if not job_id and request.GET.get("channel") == "web" and data["web_at"]:
        data["show_web"] = True
    if data["persistent"]:
        data["heading"] = get_object_or_404(
            history.owned(request).only("title", "name"), pk=handle
        ).label
    return render(request, "jobs/home.html", data, status=status)


@never_cache
@require_GET
def mainland(request: HttpRequest) -> HttpResponse:
    return render(
        request,
        "jobs/mainland.html",
        {
            "mainland": True,
            "public": PUBLIC,
            "domestic": DOMESTIC,
            "enterprises": EMPLOYERS,
        },
    )


@never_cache
def missing(request: HttpRequest, exception: Exception) -> HttpResponse:
    return render(request, "jobs/missing.html", status=404)
