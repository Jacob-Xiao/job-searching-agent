"""Browser and JSON entry points share the same task and ownership checks."""

import json
from typing import Any
from uuid import UUID, uuid4

from django.db import transaction
from django.http import (
    Http404,
    HttpRequest,
    HttpResponse,
    HttpResponseRedirect,
    JsonResponse,
)
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from .. import deepseek, history
from ..contracts import SearchSpec
from ..models import AgentEvidence, AgentTask, SearchSession
from ..natural import Clarify
from ..revisions import labels
from . import runtime
from .intent import safe_input
from .tools.registry import local_results

STATUS = {
    "running": "正在调查",
    "waiting": "需要你确认",
    "partial": "已保留部分结果",
    "stopped": "已停止",
    "done": "检索完成",
}


def payload(task: AgentTask, brief: bool = False) -> dict[str, Any]:
    session = task.session
    status = task.status
    reason = task.reason
    if (
        status == "running"
        and (timezone.now() - task.started).total_seconds() > runtime.MAX_SECONDS + 10
    ):
        status = "partial"
        reason = "任务超时或服务已重启，可补充要求重新规划。"
    data: dict[str, Any] = {
        "root": session.root,
        "url": f"/api/v1/agent/tasks/{task.pk}",
        "status": status,
        "stage": STATUS[status],
        "reason": reason,
        "revision": task.revision,
        "question": task.question,
        "steps": list(
            task.steps.order_by("pk").values("action", "summary", "revision")
        ),
    }
    if brief:
        return data
    plan = task.plan
    data.update(
        plan=plan,
        stats=task.stats,
        web=session.web_snapshot,
        web_at=session.web_at,
        sources=list(task.links.order_by("pk").values("id", "title", "url", "visited")),
        evidence=list(
            AgentEvidence.objects.filter(source__task=task)
            .order_by("-checked")
            .values("source_id", "title", "source__url", "excerpts", "checked")
        ),
    )
    picks = task.stats.get("picks", [])
    data["evidence"].sort(
        key=lambda row: (
            picks.index(row["source_id"]) if row["source_id"] in picks else len(picks)
        )
    )
    if plan.get("spec"):
        spec = SearchSpec.model_validate(plan["spec"])
        data["conditions"] = list(labels(spec).values())
        if "local" in task.stats:
            data["jobs"], data["current"] = local_results(spec, session.scope)
    return data


def _conflict(task: AgentTask, revision: object, action: str) -> str:
    if type(revision) is not int or task.revision != revision:
        return "任务已更新，请刷新。"
    if action == "stop":
        return "" if task.status in ("running", "waiting") else "任务已经结束。"
    if (
        task.status == "running"
        and (timezone.now() - task.started).total_seconds() <= runtime.MAX_SECONDS + 10
    ):
        return "任务尚未结束。"
    if task.revision >= runtime.MAX_TURNS:
        return "本会话对话轮数已达上限，请新建搜索。"
    return ""


@never_cache
@require_http_methods(["POST", "GET"])
@history.with_browser
def endpoint(request: HttpRequest, handle: UUID | None = None) -> HttpResponse:
    api = request.path.startswith("/api/")

    def error(msg: str, code: int, retry: bool = False) -> HttpResponse:
        if api:
            data: dict[str, Any] = {"error": msg}
            if retry:
                data["clarifications"] = [msg]
            return JsonResponse(data, status=code)
        return render(
            request,
            "jobs/agent.html",
            {
                "agent_error": msg,
                "back": f"/s/{handle}/" if handle else "/",
                "retry": retry,
                "original": request.POST.get("q", "") if retry else "",
                "revision": request.POST.get("revision", "0"),
            },
            status=code,
        )

    if request.method == "GET":
        if not handle:
            raise Http404
        task = get_object_or_404(
            AgentTask.objects.select_related("session"),
            session__in=history.owned(request),
            pk=handle,
        )
        info = payload(task, api and request.GET.get("brief") == "1")
        if api:
            return JsonResponse(info)
        return render(
            request,
            "jobs/agent.html",
            info
            | {
                "persistent": True,
                "heading": task.session.label,
                "active": deepseek.enabled(),
                "can_reply": task.revision < runtime.MAX_TURNS,
            },
        )
    try:
        if api:
            body = json.loads(request.body)
            if not isinstance(body, dict):
                raise ValueError
        else:
            body = {
                "text": request.POST.get("q", ""),
                "action": request.POST.get("action", "continue"),
                "revision": int(request.POST.get("revision", "0")),
            }
    except (TypeError, ValueError, RecursionError):
        return error("请检查请求格式。", 422)
    action = body.get("action", "continue")
    text = body.get("text")
    if action == "continue":
        if not safe_input(text):
            return error(
                "请用 1 至 500 字描述岗位要求，避免姓名、联系方式、网址和私人信息。",
                422,
            )
        if not deepseek.enabled():
            return error("模型当前不可用或额度不足，请使用组合筛选。", 503)
        # Review outside the transaction. Recheck ownership and state under lock.
        context = None
        if handle:
            previous = get_object_or_404(
                AgentTask, session__in=history.owned(request), pk=handle
            )
            if reason := _conflict(previous, body.get("revision"), action):
                return error(reason, 409)
            context = {"question": previous.question, "plan": previous.plan}
        try:
            deepseek.review(str(text).strip(), context=context)
        except deepseek.ReviewUnavailable as exc:
            return error(str(exc), 503, retry=True)
        except Clarify as exc:
            return error(str(exc), 422, retry=True)
        if not deepseek.enabled():
            return error("模型额度已用完，未启动寻岗。请使用组合筛选。", 503)
    elif not handle or action != "stop":
        return error("不支持此操作。", 422)
    with transaction.atomic():
        if not handle:
            session = SearchSession.objects.create(
                pk=uuid4(),
                owner_id=request.user.pk,
                browser=history.browser(request),
                scope="china",
                title="智能寻岗",
                revision=1,
                stamp=uuid4().hex,
                online=False,
            )
            task = AgentTask.objects.create(session=session)
        else:
            session = get_object_or_404(
                history.owned(request).select_for_update(), pk=handle
            )
            task = get_object_or_404(
                AgentTask.objects.select_for_update(), session=session
            )
            if reason := _conflict(task, body.get("revision"), action):
                return error(reason, 409)
            if action == "stop":
                task.status = "stopped"
                task.question = ""
            else:
                task.started = timezone.now()
                task.revision += 1
                task.status = "running"
                task.reason = ""
            task.save()
    if action == "continue":
        runtime.submit(task.pk, task.revision, str(text).strip())
    if not api:
        return HttpResponseRedirect(session.root)
    task.refresh_from_db()
    return JsonResponse(payload(task), status=200 if handle else 201)
