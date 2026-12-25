"""Acceptance tests for the opt-in research workflow."""

from typing import Any
from unittest.mock import patch

import pytest
from django.test import Client

from .models import SearchSession

QUERY = "杭州产品经理双休是硬要求"
API = "/api/v1/agent/tasks"
SPEC = {
    "must": {
        "role_any": ["product_manager"],
        "work_options_any": [{"city_any": ["CN-Hangzhou"]}],
    }
}
PLAN = {
    "spec": SPEC,
    "requirements": [{"text": "双休", "priority": "required", "check": "browser"}],
    "profile": [],
    "research": ["核实双休"],
    "questions": [],
}


@pytest.fixture
def enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JSA_DEEPSEEK_LIMIT", "40")
    monkeypatch.setenv("JSA_WEB_LIMIT", "20")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-only")
    monkeypatch.setattr("jobs.deepseek._used", 0)
    monkeypatch.setattr("jobs.deepseek._request", lambda *args: '{"decision":"ready"}')
    monkeypatch.setattr("jobs.web_jobs._used", 0)


def post(client: Client, url: str, **data: Any) -> Any:
    return client.post(url, data, content_type="application/json")


@pytest.mark.django_db
def test_agent_entry(client: Client, enabled: None) -> None:
    assert "智能寻岗" in client.get("/").content.decode()
    assert post(client, API, text="我叫小李，电话13800000000").status_code == 422
    assert not SearchSession.objects.exists()


@pytest.mark.django_db
def test_ask_resume_and_isolate(client: Client, enabled: None) -> None:
    from .agent.runtime import run

    with (
        patch("jobs.agent.runtime.submit", side_effect=run),
        patch(
            "jobs.agent.planner.decide",
            side_effect=[
                ("update_requirements", PLAN),
                ("ask_user", {"question": "你可以接受的最低月薪是多少？"}),
                (
                    "update_requirements",
                    PLAN
                    | {
                        "spec": {
                            "must": SPEC["must"]
                            | {
                                "salary": {
                                    "currency": "CNY",
                                    "period": "month",
                                    "basis": "base",
                                    "min": 20000,
                                }
                            }
                        }
                    },
                ),
                ("search_local", {}),
                ("finish_task", {}),
            ],
        ) as model,
    ):
        response = post(client, API, text=QUERY)
        assert response.status_code == 201
        data = response.json()
        assert data["status"] == "waiting" and "月薪" in data["question"]
        assert "双休" in str(data["plan"])
        assert Client().get(data["url"]).status_code == 404
        assert post(client, data["url"], revision=0, text="改上海").status_code == 409
        reply = post(
            client, data["url"], revision=data["revision"], text="月基本工资至少20000元"
        ).json()
        assert reply["status"] == "done"
        assert reply["plan"]["spec"]["must"]["salary"]["min"] == 20000
        assert "双休" in str(reply["plan"])
        assert "双休" in client.get(data["root"]).content.decode()
        assert model.call_count == 5
        assert client.get(data["url"]).json()["status"] == "done"
        assert model.call_count == 5


def test_browser_boundary() -> None:
    from .agent.tools.browser import public_url

    assert public_url("https://careers.example.org/jobs/123")
    for url in [
        "http://a.org/jobs",
        "https://127.0.0.1/jobs",
        "https://a.org:8888/jobs",
        "https://a.org/apply",
        "https://a.org/jobs?token=x",
        "https://user@a.org/jobs",
    ]:
        assert not public_url(url)


def test_constraints_survive_incomplete_model_output() -> None:
    from .agent.intent import interpret

    plan = interpret(
        PLAN | {"requirements": []},
        QUERY + "，最低月基本工资20000元，不接受外包，最好不出差",
        {},
    )
    assert plan.spec and plan.spec.must.salary and plan.spec.must.salary.min == 20000
    assert plan.spec.exclude[0].value == "outsourced"
    assert [(req.priority, req.check) for req in plan.requirements] == [
        ("required", "browser"),
        ("preferred", "browser"),
    ]
    with pytest.raises(ValueError, match="changed condition"):
        interpret(PLAN, "再查官网", plan.model_dump())


@pytest.mark.django_db
def test_missing_role_pauses_and_resumes_without_web(
    client: Client, enabled: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from .agent.runtime import run

    monkeypatch.setenv("JSA_WEB_LIMIT", "0")
    with (
        patch("jobs.agent.runtime.submit", side_effect=run),
        patch(
            "jobs.agent.planner.decide",
            side_effect=[
                (
                    "update_requirements",
                    PLAN | {"spec": None, "questions": ["职位方向？"]},
                ),
                ("ask_user", {"question": "职位方向？"}),
                ("update_requirements", PLAN),
                ("search_local", {}),
                ("finish_task", {}),
            ],
        ) as model,
    ):
        data = post(client, API, text="只考虑双休的工作").json()
        assert data["status"] == "waiting"
        assert model.call_args_list[1].args[1] == ["ask_user"]
        reply = post(client, data["url"], revision=1, text="杭州产品经理").json()
        assert reply["status"] == "done"
        assert model.call_args_list[2].args[0]["last_question"] == "职位方向？"
        assert "discover_sources" not in model.call_args_list[3].args[1]
        assert "search_web" not in model.call_args_list[3].args[1]


@pytest.mark.django_db
def test_source_budget_and_foreign_link(client: Client, enabled: None) -> None:
    from .agent.runtime import run
    from .models import DiscoveredSource

    links = [
        {"url": f"https://jobs.example{i}.org/jobs/open", "title": "公开岗位"}
        for i in range(14)
    ]
    with (
        patch("jobs.agent.runtime.submit", side_effect=run),
        patch("jobs.web_jobs._request", return_value=links),
        patch(
            "jobs.agent.planner.decide",
            side_effect=[
                ("update_requirements", PLAN),
                ("discover_sources", {"query": "杭州 产品经理"}),
                ("finish_task", {}),
            ],
        ),
    ):
        data = post(client, API, text=QUERY).json()
    assert len(data["sources"]) == 8
    foreign = DiscoveredSource.objects.first()
    assert foreign
    with (
        patch("jobs.agent.runtime.submit", side_effect=run),
        patch("jobs.web_jobs._request", return_value=links),
        patch(
            "jobs.agent.planner.decide",
            side_effect=[
                ("update_requirements", PLAN),
                ("discover_sources", {"query": "杭州 产品经理"}),
                ("browser_open", {"ref": foreign.pk}),
                ("finish_task", {}),
            ],
        ),
        patch("jobs.agent.tools.browser.Browser.call") as browser,
    ):
        second = post(client, API, text=QUERY).json()
        assert second["stats"]["unavailable_refs"] == [foreign.pk]
        browser.assert_not_called()


@pytest.mark.django_db
def test_native_tools_and_dynamic_site(client: Client, enabled: None) -> None:
    """Real Chromium and dynamic DOM, stub only external transports."""
    import json

    from .agent.runtime import run
    from .models import AgentEvidence, DiscoveredSource, Source

    calls: list[str] = []

    def chat(payload: dict[str, Any], key: str, timeout: float) -> dict[str, Any]:
        assert key == "test-only" and timeout > 0
        seq: list[tuple[str, dict[str, Any]]] = [
            ("update_requirements", PLAN | {"requirements": []}),
            ("search_local", {}),
            ("discover_sources", {"query": "杭州产品经理 企业官网"}),
            ("browser_open", {}),
            ("browser_interact", {"action": "fill", "element": 1, "value": "产品经理"}),
            ("browser_interact", {"action": "click", "element": 2}),
            ("extract_jobs", {}),
            ("finish_task", {}),
        ]
        name, args = seq[len(calls)]
        assert name in [t["function"]["name"] for t in payload["tools"]]
        messages = payload["messages"]
        if calls:
            assert messages[-1]["role"] == "tool"
            assert messages[-1]["tool_call_id"] == messages[-2]["tool_calls"][0]["id"]
            observation = json.loads(messages[-1]["content"])
            if name == "browser_open":
                args = {"ref": observation["links"][0]["ref"]}
            if name == "finish_task":
                assert "产品经理 · 周末双休" in observation["excerpts"]
                args = {
                    "picks": [
                        json.loads(messages[1]["content"])["evidence"][0]["ref"],
                        999999,
                    ]
                }
            assert "13800000000" not in str(messages)
        calls.append(name)
        return {
            "finish_reason": "tool_calls",
            "message": {
                "tool_calls": [
                    {"function": {"name": name, "arguments": json.dumps(args)}}
                ]
            },
        }

    link = "https://careers.example.org/jobs"
    html = """<title>示例招聘</title><input type="search" placeholder="职位"><button onclick="document.querySelector('p').textContent=document.querySelector('input').value+' · 周末双休'">搜索</button>
    <p></p><div>电话 13800000000</div><a href="/apply">申请</a><a href="/jobs/pm">产品经理</a>
    <script>fetch('/jobs',{method:'POST'}).catch(()=>{})</script>"""
    with (
        patch("jobs.agent.runtime.submit", side_effect=run),
        patch("jobs.deepseek.chat", side_effect=chat),
        patch(
            "jobs.web_jobs._request",
            return_value=[
                {"url": link, "title": "企业官网"},
                {"url": "https://localhost/jobs", "title": "blocked"},
            ],
        ),
        patch(
            "jobs.agent.tools.browser.read_public",
            return_value=("text/html", html.encode()),
        ) as reader,
    ):
        result = client.post("/agent/", {"q": QUERY}, follow=True)
        assert result.status_code == 200
        assert result.context["status"] == "done", result.context["steps"]
        assert len(calls) == 8
        assert "产品经理 · 周末双休" in result.content.decode()
        assert "优先查看" in result.content.decode()
        assert len(result.context["stats"]["picks"]) == 1
        reader.assert_called_once_with(link, "document")
        assert DiscoveredSource.objects.count() == 2 and not Source.objects.exists()
        assert AgentEvidence.objects.count() == 1
        assert (
            client.post(
                result.context["root"] + "manage/", {"action": "delete"}
            ).status_code
            == 200
        )
        assert (
            not AgentEvidence.objects.exists() and not DiscoveredSource.objects.exists()
        )


def test_nested_plan_is_unwrapped_only_when_unambiguous() -> None:
    from .agent.contracts import Plan

    nested = dict(SPEC, **{k: v for k, v in PLAN.items() if k != "spec"})
    assert Plan.model_validate({"spec": nested}) == Plan.model_validate(PLAN)
    with pytest.raises(ValueError):
        Plan.model_validate({"spec": nested, "profile": ["conflict"]})


@pytest.mark.django_db
def test_old_search_as_tool(client: Client, enabled: None) -> None:
    from .agent.runtime import run

    web: dict[str, Any] = {
        "status": "ready",
        "items": [
            {
                "title": "杭州产品经理",
                "url": "https://www.liepin.com/job/888.shtml",
                "verified": True,
            }
        ],
    }
    with (
        patch("jobs.agent.runtime.submit", side_effect=run),
        patch(
            "jobs.agent.planner.decide",
            side_effect=[
                ("update_requirements", PLAN),
                ("search_web", {}),
                ("finish_task", {}),
            ],
        ),
        patch("jobs.web_jobs.search", return_value=web) as legacy,
    ):
        data = post(client, API, text=QUERY).json()
        assert data["status"] == "done"
        assert data["web"]["items"] == [web["items"][0] | {"alternatives": []}]
        assert client.get(data["root"]).status_code == 200
        legacy.assert_called_once()


@pytest.mark.django_db
def test_cancel_discard_late_result(client: Client, enabled: None) -> None:
    from .agent.runtime import run

    with patch("jobs.agent.runtime.submit") as submit:
        task = post(client, API, text=QUERY).json()

    def cancel(*args: Any) -> tuple[str, dict[str, Any]]:
        assert (
            post(client, task["url"], action="stop", revision=1).json()["status"]
            == "stopped"
        )
        return "update_requirements", PLAN

    with patch("jobs.agent.planner.decide", side_effect=cancel):
        run(*submit.call_args.args)
    assert client.get(task["url"]).json()["steps"] == []


@pytest.mark.django_db
def test_budget_and_illegal_tool(
    client: Client, enabled: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from .agent.runtime import run

    with (
        patch("jobs.agent.runtime.submit", side_effect=run),
        patch(
            "jobs.agent.planner.decide",
            side_effect=[("update_requirements", PLAN), ("browser_open", {"ref": 1})],
        ),
        patch("jobs.agent.tools.browser.Browser.call") as browse,
    ):
        assert post(client, API, text=QUERY).json()["status"] == "partial"
        browse.assert_not_called()
    monkeypatch.setenv("JSA_DEEPSEEK_LIMIT", "0")
    assert post(client, API, text=QUERY).status_code == 503
    assert (
        client.post(
            "/", {"q": "杭州产品经理", "mode": "form", "role": "产品经理"}
        ).status_code
        == 302
    )


def test_reject_private_dns() -> None:
    from .agent.tools.browser import PublicConnection

    with (
        patch(
            "socket.getaddrinfo",
            return_value=[(None, None, None, None, ("127.0.0.1", 443))],
        ),
        patch("socket.create_connection") as connect,
        pytest.raises(ValueError),
    ):
        PublicConnection("jobs.example.org").connect()
    connect.assert_not_called()


@pytest.mark.django_db(transaction=True)
def test_running_ui_and_worker(live_server: Any, enabled: None) -> None:
    """Exercise submit, CSRF, thread pool, progress, answer and restore in Chromium."""
    from playwright.sync_api import Error, expect, sync_playwright

    with (
        patch(
            "jobs.agent.planner.decide",
            side_effect=[
                ("update_requirements", PLAN),
                ("ask_user", {"question": "希望优先查找哪些企业？"}),
                ("update_requirements", PLAN | {"research": ["企业招聘官网"]}),
                ("search_local", {}),
                ("finish_task", {}),
            ],
        ) as calls,
        sync_playwright() as driver,
    ):
        for channel in ("chrome", "msedge", None):
            try:
                browser = driver.chromium.launch(channel=channel, headless=True)
                break
            except Error:
                if not channel:
                    raise
        page = browser.new_page(viewport={"width": 390, "height": 844})
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(live_server.url + "/")
        with patch(
            "jobs.deepseek._request",
            return_value='{"decision":"clarify","question":"请补充工作城市。"}',
        ):
            page.locator("input[name=q]").first.fill("你好")
            page.get_by_role("button", name="搜索岗位", exact=True).click()
            expect(page.get_by_role("alert")).to_have_text("请补充工作城市。")
            expect(page.locator("input[name=q]").first).to_have_value("你好")
            page.get_by_role("button", name="智能寻岗", exact=True).click()
            expect(page.get_by_role("alert")).to_have_text("请补充工作城市。")
            expect(page.get_by_label("调整求职要求")).to_have_value("你好")
            calls.assert_not_called()
        page.get_by_label("调整求职要求").fill(QUERY)
        page.get_by_role("button", name="重新提交", exact=True).click()
        expect(page.get_by_text("希望优先查找哪些企业？", exact=True)).to_be_visible(
            timeout=12000
        )
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.get_by_label("补充要求", exact=True).fill("先查看企业招聘官网")
        page.get_by_role("button", name="继续寻岗").click()
        expect(page.locator(".research-state")).to_have_text("检索完成", timeout=12000)
        page.set_viewport_size({"width": 1440, "height": 900})
        page.reload()
        expect(page.locator(".research")).to_contain_text("企业招聘官网")
        assert not errors and calls.call_count == 5
        browser.close()


@pytest.mark.django_db
def test_reject_invalid_call_and_retry_without_side_effects(
    client: Client, enabled: None
) -> None:
    from .agent.runtime import run

    with (
        patch("jobs.agent.runtime.submit", side_effect=run),
        patch(
            "jobs.deepseek.chat",
            return_value={
                "finish_reason": "tool_calls",
                "message": {
                    "tool_calls": [
                        {"function": {"name": "search_web", "arguments": "{}"}}
                    ]
                },
            },
        ),
        patch("jobs.web_jobs.search") as search,
    ):
        data = post(client, API, text=QUERY).json()
        assert data["status"] == "partial" and not data["steps"]
        search.assert_not_called()
        assert client.get(data["url"]).json()["status"] == "partial"


@pytest.mark.django_db
def test_no_progress_and_step_budget(
    client: Client, enabled: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from .agent import runtime

    with (
        patch("jobs.agent.runtime.submit", side_effect=runtime.run),
        patch(
            "jobs.agent.planner.decide",
            side_effect=[("update_requirements", PLAN)] + [("search_local", {})] * 3,
        ),
    ):
        data = post(client, API, text=QUERY).json()
        assert data["status"] == "partial" and "新信息" in data["reason"]
    monkeypatch.setattr(runtime, "MAX_STEPS", 1)
    with (
        patch("jobs.agent.runtime.submit", side_effect=runtime.run),
        patch("jobs.agent.planner.decide", return_value=("update_requirements", PLAN)),
    ):
        data = post(client, API, text=QUERY).json()
        assert data["status"] == "partial" and len(data["steps"]) == 1


@pytest.mark.live
@pytest.mark.django_db
def test_live_agent_discovery(client: Client) -> None:
    """Opt in with explicit process budgets. Never log credentials or raw provider replies."""
    import os

    from . import deepseek, web_jobs
    from .agent import runtime

    if os.getenv("JSA_AGENT_ACCEPTANCE") != "1":
        pytest.skip("requires a separate, explicit agent acceptance budget")
    assert 0 < int(os.environ["JSA_DEEPSEEK_LIMIT"]) <= 12 and 0 < web_jobs.limit() <= 9
    query = "上海酒店主厨，必须双休。请优先用新的企业招聘官网或酒店集团招聘入口，浏览并提取公开片段，不用综合平台。"
    if os.getenv("JSA_AGENT_HOTEL_FOCUS") == "1":
        query += "本轮先查上海半岛酒店集团 HSH 的招聘官网，优先查看集团的厨师岗位详情。"
    try:
        with patch("jobs.agent.runtime.submit", side_effect=runtime.run):
            data = post(client, API, text=query).json()
            print("agent", data.get("status"), data.get("reason"), data.get("plan"))
            print("steps", [(s["action"], s["summary"]) for s in data.get("steps", [])])
            print(
                "sources",
                len(data.get("sources", [])),
                "evidence",
                len(data.get("evidence", [])),
            )
            assert data["plan"]["spec"]["must"]["role_any"]
            assert "双休" in str(data["plan"]["requirements"])
            assert any(s["action"] == "discover_sources" for s in data["steps"])
            assert data["sources"]
            assert any(l["visited"] for l in data["sources"])
            assert data["status"] in ("done", "waiting", "partial")
    finally:
        print("model attempts", deepseek._used, "search attempts", web_jobs._used)


def test_provider_role_aliases_and_redundant_country() -> None:
    from .agent.contracts import Plan

    raw = {
        "must": {
            "role_any": [
                "主厨",
                "厨师长",
                "总厨",
                "chef de cuisine",
                "executive chef",
                "head chef",
            ],
            "work_options_any": [
                {"city_any": ["CN-Shanghai"], "country": "CN", "remote": False}
            ],
        }
    }
    plan = Plan.model_validate(PLAN | {"spec": raw})
    assert plan.spec and plan.spec.must.role_any == ["head_chef"]
    assert plan.spec.must.work_options_any[0].country is None
    with pytest.raises(ValueError):
        Plan.model_validate(
            PLAN
            | {
                "spec": {
                    "must": {
                        "work_options_any": [
                            {
                                "city_any": ["CN-Shanghai"],
                                "country": "US",
                                "remote": False,
                            }
                        ]
                    }
                }
            }
        )
