"""Bounded agent loop. Keep network work outside transactions and stale writes out."""

import logging
from concurrent.futures import ThreadPoolExecutor
from threading import BoundedSemaphore
from time import monotonic
from typing import Any
from uuid import UUID, uuid4

from django.db import DatabaseError, close_old_connections, connections, transaction
from django.utils import timezone
from playwright.sync_api import Error as BrowserError

from .. import deepseek, web_jobs
from ..models import AgentEvidence, AgentStep, AgentTask, SearchSession
from . import planner
from .contracts import TOOLS
from .intent import headline, interpret, safe_input
from .tools.registry import MAX_PAGES, Executor, Observation, available, refs, remember

MAX_STEPS = 12
MAX_SECONDS = 180
MAX_TURNS = 10
_POOL = ThreadPoolExecutor(max_workers=4, thread_name_prefix="job-agent")
_SLOTS = BoundedSemaphore(4)
logger = logging.getLogger(__name__)


def submit(pk: UUID, revision: int, text: str) -> None:
    if not _SLOTS.acquire(blocking=False):
        partial(pk, revision, "当前研究任务已满，请稍后重试。")
        return

    def worker() -> None:
        try:
            close_old_connections()
            run(pk, revision, text)
        finally:
            connections.close_all()
            _SLOTS.release()

    _POOL.submit(worker)


def partial(pk: UUID, revision: int, reason: str) -> None:
    AgentTask.objects.filter(pk=pk, revision=revision, status="running").update(
        status="partial", reason=reason
    )


def context(task: AgentTask, text: str, step: int, seconds: int) -> dict[str, Any]:
    return {
        "user_input": text,
        "plan": task.plan,
        "last_question": task.question,
        "stats": task.stats,
        "links": refs(task),
        "evidence": [
            {"ref": row.source_id, "title": row.title, "excerpts": row.excerpts[:3]}
            for row in AgentEvidence.objects.filter(source__task=task).order_by(
                "-checked"
            )[:6]
        ],
        "recent": [
            {"action": a, "summary": s}
            for a, s in task.steps.order_by("-pk").values_list("action", "summary")[:8]
        ],
        "remaining": {
            "decisions": MAX_STEPS - step,
            "seconds": seconds,
            "pages": MAX_PAGES - task.pages,
        },
    }


@transaction.atomic
def save(task: AgentTask, action: str, obs: Observation) -> bool:
    # Same lock order as session deletion. No browser or provider calls in here.
    session = SearchSession.objects.select_for_update().filter(pk=task.pk).first()
    if (
        not session
        or not AgentTask.objects.select_for_update()
        .filter(pk=task.pk, revision=task.revision, status="running")
        .exists()
    ):
        return False
    if action == "update_requirements":
        session.title = task.session.title
        session.spec = task.plan["spec"]
        session.revision = task.revision
        session.stamp = uuid4().hex
        session.online = False
        session.web_snapshot = None
        session.web_at = None
        task.stats = {}
    task.session = session
    remember(task, obs)
    if action in ("update_requirements", "search_web"):
        session.save()
    task.save()
    AgentStep.objects.create(
        task=task, revision=task.revision, action=action, summary=obs.summary[:200]
    )
    return True


def run(pk: UUID, revision: int, text: str) -> None:
    task = (
        AgentTask.objects.select_related("session")
        .filter(pk=pk, revision=revision, status="running")
        .first()
    )
    if not task:
        return
    deadline = (
        monotonic() + MAX_SECONDS - (timezone.now() - task.started).total_seconds()
    )

    def active() -> bool:
        return AgentTask.objects.filter(
            pk=pk, status="running", revision=revision
        ).exists()

    executor = Executor(deadline, active, task.pages)
    last = None
    opened = False
    repeated = 0
    failures = 0
    previous: tuple[str, str] | None = None
    try:
        for step in range(MAX_STEPS):
            seconds = int(deadline - monotonic())
            if not active():
                return
            if seconds < 1 or not deepseek.enabled():
                partial(pk, revision, "时间或模型额度不足，已保留当前进度。")
                return
            options = available(task, step == 0, opened)
            state = context(task, text if not step else "", step, seconds)
            name, args = planner.decide(state, options, last, min(seconds, 30))
            if name not in options or monotonic() >= deadline or not active():
                partial(pk, revision, "规划动作不可用或已超时，已保留当前进度。")
                return
            parsed = TOOLS[name][0].model_validate(args)
            args = parsed.model_dump()
            if name == "update_requirements":
                plan = interpret(args, text, task.plan)
                task.session.title = headline(plan)
                task.plan = plan.model_dump(mode="json", exclude_defaults=True)
                task.question = ""
                obs = Observation("已拆解搜索要求与待核实事项")
            elif name == "ask_user":
                if not safe_input(args["question"]):
                    raise ValueError("unsafe question")
                task.status = "waiting"
                task.question = args["question"]
                obs = Observation("等待你补充求职要求")
            elif name == "finish_task":
                allowed = set(
                    task.links.filter(evidence__isnull=False).values_list(
                        "pk", flat=True
                    )
                )
                task.stats["picks"] = [
                    ref for ref in dict.fromkeys(args["picks"]) if ref in allowed
                ]
                task.status = "done"
                obs = Observation("本轮检索结束")
            else:
                try:
                    obs = executor.execute(task, name, args)
                    opened = opened or obs.page is not None
                    failures = 0
                except (*web_jobs.NETWORK_ERRORS, BrowserError, OverflowError):
                    failures += 1
                    if name == "browser_open":
                        opened = False
                        task.stats.setdefault("unavailable_refs", []).append(
                            args["ref"]
                        )
                    obs = Observation(
                        "该工具不可用或请求未通过检查，请换用其他渠道",
                        {"error": "unavailable"},
                    )
            task.pages = executor.initial_pages + executor.browser.documents
            if not save(task, name, obs) or task.status != "running":
                return
            last = {
                "name": name,
                "args": args if not obs.data.get("error") else {},
                "result": obs.data,
            }
            signature = (name, str(obs.data))
            repeated = repeated + 1 if signature == previous else 0
            previous = signature
            if repeated >= 2 or failures >= 3:
                partial(pk, revision, "连续操作未获得新信息，已停止并保留线索。")
                return
        partial(pk, revision, "已达到本轮规划上限，已保留现有结果。")
    except (*web_jobs.NETWORK_ERRORS, IndexError, OverflowError) as exc:
        logger.warning(
            "Agent planning interrupted (%s at %s)",
            type(exc).__name__,
            _failure_location(exc),
        )
        partial(
            pk,
            revision,
            "模型响应无效、约束有冲突或服务不可用。可补充说明或使用普通搜索。",
        )
    except (DatabaseError, BrowserError, RuntimeError) as exc:
        logger.error("Agent worker stopped (%s)", type(exc).__name__)
        partial(pk, revision, "研究任务中断，已保留当前进度。")
    finally:
        executor.close()


def _failure_location(exc: Exception) -> str:
    from traceback import extract_tb

    frame = extract_tb(exc.__traceback__)[-1]
    return f"{frame.name}:{frame.lineno}"
