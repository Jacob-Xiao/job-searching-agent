"""Browser sessions retain conditions and web results across cache eviction."""

import time
from typing import Any
from unittest.mock import patch

import pytest
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import Client

from .ingestion import sync
from .models import SavedSearch, SearchSession
from .retention import replay

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("sample_catalog")]


def nav(client: Client, url: str = "/") -> str:
    response = client.get(url)
    assert response.status_code == 200
    return (
        response.content.decode()
        .split('<aside id="sidebar"', 1)[1]
        .split("</aside>")[0]
    )


def test_switch_after_fifteen_minutes(client: Client) -> None:
    web = {
        "status": "ready",
        "items": [{"title": "原结果", "url": "https://example.org"}],
    }
    with patch("jobs.search.web_jobs.search", return_value=web) as fetch:
        a = client.post("/china/", {"q": "上海主厨"}, follow=True)
        b = client.post("/china/", {"q": "杭州产品经理"}, follow=True)
        first, second = a.context["root"], b.context["root"]
        assert "example.org" not in str(list(SearchSession.objects.values()))
        assert "原结果" not in str(list(SearchSession.objects.values()))
        with patch("time.time", return_value=time.time() + 960):
            assert client.get(first).status_code == 200
            sidebar = nav(client, second)
            assert sidebar.index("杭州产品经理") < sidebar.index("上海主厨")
            assert first in nav(client) and second in nav(client)
            assert client.get(a.context["url"]).json()["web"] == web
            assert fetch.call_count == 2
        cache.clear()
        restored = client.get(first)
        assert restored.status_code == 200
        assert "重新搜索" in restored.content.decode()
        assert restored.context["expired_web"] and not restored.context["web"]
        assert fetch.call_count == 2
        retry = client.post(first, {"action": "refresh", "revision": 1}, follow=True)
        assert retry.context["web"] == web and fetch.call_count == 3
        assert nav(client).count(first + '"') == 1


def test_guest_reopen_rename_and_delete(client: Client) -> None:
    sync("demo-local")
    page = client.post("/", {"q": "杭州"}, follow=True)
    root = page.context["root"]
    url = root + "manage/"
    assert client.post(url, {"action": "rename", "name": "  "}).status_code == 422
    assert client.post(url, {"action": "rename", "name": "长" * 41}).status_code == 422
    assert client.get(url).status_code == 405
    assert (
        client.post(url, {"action": "rename", "name": " 杭州 <研发> "}).status_code
        == 200
    )
    stranger = Client()
    assert stranger.get(root).status_code == 404
    assert stranger.post(url, {"action": "delete"}).status_code == 404
    assert stranger.post(url, {"action": "rename", "name": "改名"}).status_code == 404
    assert root not in nav(stranger)
    cache.clear()
    client.cookies.pop("sessionid")
    assert "杭州 &lt;研发&gt;" in nav(client)
    restored = client.get(root)
    assert restored.context["total"] == page.context["total"] > 0
    assert client.post(url, {"action": "delete"}).status_code == 200
    assert root not in nav(client)
    assert (
        client.get(root).status_code
        == client.get(page.context["url"]).status_code
        == 404
    )


def test_member_history_isolated_and_revisioned(client: Client) -> None:
    sync("demo-local")
    member = User.objects.create_user("owner")
    observer = Client()
    observer.force_login(member)
    guest = client.post("/", {"q": "杭州"}, follow=True).context["root"]
    client.force_login(member)
    assert guest not in nav(client)
    page = client.post("/", {"q": "数据分析师"}, follow=True)
    root = page.context["root"]
    assert root in nav(observer, "/library/")
    assert observer.get(root).status_code == 200
    saved = client.post(
        "/api/v1/saved-searches",
        {"search": page.context["id"], "revision": 1},
        content_type="application/json",
    )
    assert saved.status_code == 201
    assert (
        client.post(
            root + "manage/", {"action": "rename", "name": "目标岗位"}
        ).status_code
        == 200
    )
    client.post(root, {"revision": 1, "action": "edit", "text": "只看上海"})
    assert observer.get(root).context["revision"] == 2
    cache.clear()
    assert "目标岗位" in nav(observer, root)
    undo = observer.post(root, {"revision": 2, "action": "undo"}, follow=True)
    assert undo.context["revision"] == 3
    assert undo.context["total"] == page.context["total"]
    assert client.get(root).status_code == 200
    assert observer.post(root + "manage/", {"action": "delete"}).status_code == 200
    assert client.get(root).status_code == 404
    assert SavedSearch.objects.filter(owner=member).exists()


def test_no_phantom_sessions_or_cross_site_mutations(client: Client) -> None:
    client.get("/china/")
    client.get("/live/")
    assert client.post("/", {"q": "上海后端，30K"}).status_code == 422
    assert "data-session-id=" not in nav(client)
    root = client.post("/", {"q": "上海主厨"}, follow=True).context["root"]
    attacker = Client(enforce_csrf_checks=True)
    attacker.cookies.update(client.cookies)
    assert attacker.post(root + "manage/", {"action": "delete"}).status_code == 403
    assert root in nav(client)


def test_removed_session_cannot_return_after_restore(client: Client) -> None:
    # Simulate a backup restored before deletion, then replay the deletion ledger.
    result = client.post("/", {"q": "上海主厨"}, follow=True)
    saved = SearchSession.objects.get()
    assert saved.browser and saved.browser != client.cookies["jsa_history"].value
    assert client.cookies["jsa_history"]["httponly"]
    assert client.cookies["jsa_history"]["max-age"]
    url = result.context["root"] + "manage/"
    assert client.post(url, {"action": "delete"}).status_code == 200
    saved.save(force_insert=True)
    replay()
    assert not SearchSession.objects.exists()


def test_api_search_remains_temporary(client: Client) -> None:
    response = client.post(
        "/api/v1/searches", {"text": "杭州产品经理"}, content_type="application/json"
    )
    assert response.status_code == 200
    assert not SearchSession.objects.exists()
    cache.clear()
    assert client.get(response.json()["url"]).status_code == 404


def web_result(title: str) -> dict[str, Any]:
    return {
        "status": "ready",
        "semantic": True,
        "items": [
            {
                "title": title,
                "source": "猎聘",
                "url": "https://www.liepin.com/job/1234567890.shtml",
                "location": title[:2],
                "page_date": "2026-12-24",
                "company": "示例公司",
                "verified": True,
                "alternatives": [
                    {
                        "source": "智联招聘",
                        "url": "https://www.zhaopin.com/jobdetail/CC123J456.htm",
                    }
                ],
            }
        ],
        "platforms": [
            {
                "name": "猎聘",
                "state": "完成",
                "returned": 4,
                "attempted": 2,
                "shown": 1,
                "verified": 1,
                "reasons": {"职位不符": 3},
            }
        ],
    }


def test_web_history_survives_eviction(client: Client) -> None:
    chef = web_result("上海主厨原岗位")
    manager = web_result("杭州产品经理原岗位")
    with patch("jobs.search.web_jobs.search", side_effect=[chef, manager]) as fetch:
        a = client.post("/china/", {"q": "上海主厨"}, follow=True)
        b = client.post("/china/", {"q": "杭州产品经理"}, follow=True)
        first, second = a.context["root"], b.context["root"]
        with patch("time.time", return_value=time.time() + 1860):
            assert client.get(first).context["web"] == chef
        cache.clear()
        client.cookies.pop("sessionid")
        assert Client().get(first).status_code == 404
        assert first + "?channel=web" in nav(client)
        for root, expected in [(second, manager), (first, chef)]:
            page = client.get(root + "?channel=web")
            assert page.context["web"] == expected and page.context["show_web"]
            assert not page.context["expired_web"]
            assert 'value="refresh">重新搜索</button>' not in page.content.decode()
            assert page.context["web_at"] is not None
            assert "同岗入口" in page.content.decode()
            assert client.get(page.context["url"]).json()["web"] == expected
        assert fetch.call_count == 2
        assert client.post(first + "manage/", {"action": "delete"}).status_code == 200
        cache.clear()
        assert client.get(first).status_code == 404
        assert "上海主厨原岗位" not in str(list(SearchSession.objects.values()))
        assert client.get(second).context["web"] == manager


@pytest.mark.parametrize("status", ["failed", "limited", "disabled"])
def test_refresh_keeps_last_success(client: Client, status: str) -> None:
    original = web_result("上海主厨旧岗位")
    newer = web_result("上海主厨新岗位")
    with patch(
        "jobs.search.web_jobs.search", side_effect=[original, {"status": status}, newer]
    ) as fetch:
        page = client.post("/china/", {"q": "上海主厨"}, follow=True)
        root = page.context["root"]
        cache.clear()
        sorted_page = client.post(
            root,
            {"action": "edit", "revision": 1, "field": "sort", "value": "published"},
            follow=True,
        )
        assert sorted_page.context["web_at"] == page.context["web_at"]
        assert fetch.call_count == 1
        refresh = {"action": "refresh", "revision": 2}
        failed = client.post(root, refresh, follow=True)
        assert "仍显示上次的联网结果" in failed.content.decode()
        cache.clear()
        restored = client.get(root)
        assert restored.context["web_at"] == page.context["web_at"]
        assert restored.context["web"] == original
        assert client.post(root, refresh).status_code == 302
        cache.clear()
        assert client.get(root).context["web"] == newer
        assert fetch.call_count == 3


def test_web_snapshot_only_saves_public_fields(client: Client) -> None:
    member = User.objects.create_user("web-owner")
    client.force_login(member)
    web = web_result("上海主厨")
    web["raw"] = web["platforms"][0]["response"] = "不保存"
    job = web["items"][0]
    job["summary"] = job["alternatives"][0]["body"] = "不保存"
    job["url"] += "?tracking=123"
    job["alternatives"].append({"source": "不保存", "url": "javascript:alert(1)"})
    with patch("jobs.search.web_jobs.search", return_value=web) as fetch:
        page = client.post("/china/", {"q": "上海主厨"}, follow=True)
        root = page.context["root"]
        assert SearchSession.objects.get().web_snapshot == web_result("上海主厨")
        cache.clear()
        stranger = Client()
        stranger.force_login(User.objects.create_user("other-web-user"))
        assert stranger.get(root).status_code == 404
        other_browser = Client()
        other_browser.force_login(member)
        assert other_browser.get(root).context["web"] == web_result("上海主厨")
        assert fetch.call_count == 1


def test_changed_conditions_replace_web_snapshot(client: Client) -> None:
    empty = {"status": "empty", "items": [], "platforms": [], "semantic": False}
    with patch(
        "jobs.search.web_jobs.search", side_effect=[web_result("杭州产品经理"), empty]
    ) as fetch:
        page = client.post("/china/", {"q": "产品经理"}, follow=True)
        root = page.context["root"]
        cache.clear()
        assert (
            client.post(
                root, {"revision": 1, "action": "edit", "text": "只看上海"}
            ).status_code
            == 302
        )
        cache.clear()
        restored = client.get(root + "?channel=web")
        assert restored.context["web"] == empty
        assert "杭州产品经理" not in restored.content.decode()
        assert "未找到符合关键词" in restored.content.decode()
        assert fetch.call_count == 2


def test_login_preserves_all_snapshots_with_same_label(client: Client) -> None:
    account = User.objects.create_user("merge", password="test-merge-only")
    signed = Client()
    signed.force_login(account)
    other = Client()
    creds = {"username": "merge", "password": "test-merge-only"}
    results = [
        web_result(title)
        for title in ("账号原岗位", "访客主厨甲", "访客主厨乙", "杭州产品经理原岗位")
    ]
    with patch("jobs.search.web_jobs.search", side_effect=results) as fetch:
        pages = [
            browser.post("/china/", {"q": query}, follow=True)
            for browser, query in [
                (signed, "上海主厨"),
                (client, "上海主厨"),
                (client, "上海主厨"),
                (client, "杭州产品经理"),
            ]
        ]
        roots = [page.context["root"] for page in pages]
        assert (
            client.post(
                roots[3] + "manage/", {"action": "rename", "name": "杭州精选"}
            ).status_code
            == 200
        )
        outside = other.post("/live/", {"q": "数据分析师"}, follow=True).context["root"]
        assert (
            client.post("/accounts/login/", creds | {"password": "wrong"}).status_code
            == 200
        )
        assert roots[1] in nav(client) and roots[1] not in nav(signed)
        before = list(
            SearchSession.objects.filter(
                pk__in=[p.context["id"] for p in pages[1:]]
            ).values()
        )
        assert len(before) == 3
        cache.clear()
        merged = client.post(
            "/accounts/login/", creds | {"next": roots[1] + "?channel=web"}, follow=True
        )
        assert merged.status_code == 200
        assert "已合并 3 个会话" in merged.content.decode()
        sidebar = nav(client)
        assert "杭州精选" in sidebar and outside not in sidebar
        assert (
            len(set(roots)) == 4
            and SearchSession.objects.filter(owner=account).count() == 4
        )
        for old in before:
            assert SearchSession.objects.filter(pk=old["id"]).values().get() == old | {
                "owner_id": account.pk,
                "browser": "",
            }
        for root, expected in zip(roots, results, strict=True):
            assert sidebar.count(root + "?channel=web") == 1
            page = signed.get(root + "?channel=web")
            assert page.context["web"] == expected and page.context["show_web"]
            assert other.get(root).status_code == 404
        assert other.get(outside).status_code == 200
        client.post("/accounts/logout/")
        assert client.get(roots[1]).status_code == 404
        client.post("/accounts/login/", creds)
        assert SearchSession.objects.filter(owner=account).count() == 4
        assert (
            client.post(roots[1] + "manage/", {"action": "delete"}).status_code == 200
        )
        assert client.get(roots[2]).context["web"] == results[2]
        assert fetch.call_count == 4


def test_guest_claim_backup_replay(client: Client) -> None:
    account = User.objects.create_user("restore", password="test-restore-only")
    client.post("/china/", {"q": "上海主厨"})
    client.post("/china/", {"q": "杭州产品经理"})
    original, other = SearchSession.objects.all()
    client.post(
        "/accounts/login/", {"username": "restore", "password": "test-restore-only"}
    )
    assert SearchSession.objects.filter(owner=account).count() == 2
    # Simulate a backup with one pre-merge row and one already owned by the account.
    original.save(force_update=True)
    replay()
    assert not SearchSession.objects.filter(pk=original.pk).exists()
    assert SearchSession.objects.get(pk=other.pk).owner == account
