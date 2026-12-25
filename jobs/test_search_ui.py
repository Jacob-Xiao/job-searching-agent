"""The workspace uses the same revisioned searches and original entry URLs."""

from unittest.mock import patch

import pytest
from django.contrib.auth.models import User
from django.test import Client

from .ingestion import sync
from .test_mainland_feed import feed

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("sample_catalog")]


def test_start_and_browse(client: Client) -> None:
    start = client.get("/").content.decode()
    assert "想找什么样的工作" in start and 'name="q"' in start
    assert 'id="sidebar"' in start and 'name="mode" value="form"' in start
    assert 'name="action" value="edit"' not in start
    for url in ("/china/", "/live/"):
        browse = client.get(url).content.decode()
        assert 'id="local"' in browse and 'name="q"' in browse
        assert 'value="supplement"' in browse
    invalid = client.post("/", {"q": "上海后端，30K"})
    assert invalid.status_code == 422
    assert 'value="上海后端，30K"' in invalid.content.decode()


def test_current_session_in_sidebar(client: Client) -> None:
    def sidebar(html: str) -> str:
        return html.split('<aside id="sidebar"', 1)[1].split("</aside>", 1)[0]

    for url in ("/", "/china/", "/live/"):
        nav = sidebar(client.get(url).content.decode())
        assert 'id="current-session" hidden' in nav
    invalid = client.post("/", {"q": "上海后端，30K"})
    assert 'id="current-session" hidden' in sidebar(invalid.content.decode())

    with patch(
        "jobs.search.web_jobs.search", return_value={"status": "failed"}
    ) as fetch:
        result = client.post("/china/", {"q": "上海主厨"}, follow=True)
        assert result.status_code == 200
        assert "联网搜索暂时失败" in result.content.decode()
        for page in (result, client.get(result.context["root"])):
            nav = sidebar(page.content.decode())
            assert 'id="current-session" hidden' not in nav
            assert "当前会话" in nav and "上海主厨" in nav and "已完成" in nav
            assert "已保存的搜索" not in nav
        fetch.assert_called_once()


def test_compare_and_refine(client: Client) -> None:
    sync("demo-local")
    page = client.post("/", {"q": "数据分析师，月基本工资至少 25000 元"}, follow=True)
    text = page.content.decode()
    assert "你的要求" in text and "匹配依据" in text
    assert "25–35K/月" in text and "14薪" in text
    assert 'id="detail"' in text and "返回列表" in text
    assert 'name="text"' in text and "前往申请" in text
    root = page.context["root"]
    row = page.context["uncertain"][0]
    detail = client.get(row["view"]).content.decode()
    assert "¥5,000" in detail and "¥25,000 起吗" in detail
    assert row["entry"] in detail and "¥20,000–30,000" in detail
    data = client.get(page.context["url"]).json()
    assert "pay_info" not in data["matches"][0]
    assert "experience_info" not in data["matches"][0]
    assert "¥5,000" not in text
    preview = client.post(root, {"revision": 1, "action": "preview", "field": "salary"})
    assert "确认移除" in preview.content.decode()
    edited = client.post(
        root, {"revision": 1, "action": "edit", "text": "只看上海"}, follow=True
    )
    assert edited.context["can_undo"] and 'value="undo"' in edited.content.decode()
    assert "需确认" in edited.content.decode()
    assert "上海数据分析师" in edited.content.decode().split("</aside>", 1)[0]
    assert client.post(root, {"revision": 1, "action": "undo"}).status_code == 409
    restored = client.post(root, {"revision": 2, "action": "undo"}, follow=True)
    assert restored.context["match_count"] == 1
    assert "上海数据分析师" not in restored.content.decode().split("</aside>", 1)[0]


def test_web_first_only_when_local_empty(client: Client) -> None:
    web = {
        "items": [
            {
                "url": "https://example.invalid/role",
                "title": "数据分析师",
                "alternatives": [
                    {"source": "另一站", "url": "https://example.invalid/b"}
                ],
                "verified": True,
            }
        ],
        "status": "ready",
        "platforms": [{"name": "招聘平台", "attempted": 1}],
    }
    with patch("jobs.search.web_jobs.search", return_value=web) as fetch:
        for local in (False, True):
            if local:
                with patch("jobs.yubhub.read_feed", return_value=feed()):
                    sync("yubhub-beijing")
            page = client.post("/china/", {"q": "数据分析师"}, follow=True)
            body = page.content.decode()
            assert page.context["show_web"] is not local
            if local:
                assert "无法收藏或提交反馈" in body
                assert "/api/v1/favorites" not in body
            assert 'id="web-tab"' in body and 'id="local-tab"' in body
            assert "同岗入口" in body and "核验尝试" in body
            assert 'href="#platforms"' in body and 'id="platforms"' in body
            assert 'rel="noopener noreferrer"' in body
            client.get(page.context["root"])
        assert fetch.call_count == 2


def test_signed_in_workspace(client: Client) -> None:
    sync("demo-local")
    client.force_login(User.objects.create_user("user1"))
    result = client.post("/", {"q": "杭州"}, follow=True)
    html = result.content.decode()
    assert "/api/v1/favorites" in html and "/api/v1/feedback" in html
    saved = client.post(
        "/api/v1/saved-searches",
        {"search": result.context["id"], "revision": 1},
        content_type="application/json",
    ).json()
    link = f"/api/v1/saved-searches/{saved['id']}"
    assert link in client.get("/").content.decode()
    assert link not in Client().get("/").content.decode()
    nav = client.get(result.context["root"]).content.decode().split("</aside>", 1)[0]
    assert "当前会话" in nav and "已保存的搜索" in nav and link in nav


@pytest.mark.parametrize(
    "override",
    [
        {"currency": "USD"},
        {"period": "year"},
        {"estimated": True},
        {"basis": "total"},
        {"high": None},
        {"low": None},
    ],
)
def test_incomparable_pay_has_no_gap(
    client: Client, override: dict[str, object]
) -> None:
    from .models import Posting

    sync("demo-local")
    job = Posting.objects.get(company="蓝屿出行")
    job.facts["variants"][0]["salary"].update(override)
    job.save(update_fields=["facts"])
    response = client.post(
        "/", {"q": "上海数据分析师，月基本工资至少 25000 元"}, follow=True
    )
    assert response.status_code == 200
    assert response.context["selected"]["company"] == job.company
    assert "薪资" in response.context["selected"]["reasons"]
    assert "薪资需确认" not in response.content.decode()
    assert "salary_gap" not in response.context["selected"]


def test_open_feedback_and_original_fields(client: Client) -> None:
    sync("demo-local")
    client.force_login(User.objects.create_user("reader"))
    page = client.post("/", {"q": "杭州数据分析师"}, follow=True)
    row = page.context["selected"]
    document = client.get(row["view"]).content.decode()
    assert row["entry"] in document
    assert 'name="kind"' in document and "岗位失效" in document
    assert "核对时间" in document and "可见至" in document and "字段依据" in document
    assert "3–5 年" in document
