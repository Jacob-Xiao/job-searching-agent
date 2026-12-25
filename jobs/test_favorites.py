"""Favorites in the browser workspace, including durable web links."""

from unittest.mock import patch

import pytest
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import Client

from .history import COOKIE
from .ingestion import sync
from .models import Marker, Posting, WebFavorite
from .retention import replay
from .test_history import web_result

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("sample_catalog")]
URL = "/library/favorites/"


@pytest.fixture
def member(client: Client) -> Client:
    client.force_login(User.objects.create_user("reader"))
    return client


def test_web_favorite_survives_session_and_undo(member: Client) -> None:
    result = web_result("上海主厨原岗位")
    with patch("jobs.search.web_jobs.search", return_value=result) as fetch:
        page = member.post("/china/", {"q": "上海主厨"}, follow=True)
        data = page.context
        link = result["items"][0]["url"]
        assert "<form data-bookmark" in page.content.decode()
        add = {
            "action": "add",
            "search": data["id"],
            "stamp": data["snapshot"],
            "url": link,
        }
        first = member.post(URL, add).json()
        assert first["total"] == 1
        assert member.post(URL, add).json()["id"] == first["id"]
        cache.clear()
        assert 'aria-pressed="true"' in member.get(data["root"]).content.decode()
        assert (
            member.post(data["root"] + "manage/", {"action": "delete"}).status_code
            == 200
        )
        cache.clear()
        second = Client()
        second.force_login(User.objects.get(username="reader"))
        html = second.get(URL).content.decode()
        assert "上海主厨原岗位" in html and f'href="{link}"' in html
        removed = second.post(
            URL, {"action": "remove", "kind": "web", "id": first["id"]}
        ).json()
        assert removed["total"] == 0
        assert link not in member.get(URL).content.decode()
        undo = {"action": "undo", "token": removed["undo"]}
        restored = second.post(URL, undo).json()
        assert restored["id"] != first["id"] and restored["total"] == 1
        assert second.post(URL, undo).status_code == 409
        cache.clear()
        assert link in member.get(URL).content.decode()
        assert fetch.call_count == 1


def test_ownership_revision_csrf_and_replay(member: Client) -> None:
    result = web_result("杭州产品经理")
    with patch("jobs.search.web_jobs.search", return_value=result):
        data = member.post("/china/", {"q": "杭州产品经理"}, follow=True).context
    add = {
        "action": "add",
        "search": data["id"],
        "stamp": data["snapshot"],
        "url": result["items"][0]["url"],
    }
    guest = Client()
    assert guest.get(URL).context["cards"] == []
    assert guest.post(URL, add).status_code == 404
    other = Client()
    other.force_login(User.objects.create_user("other"))
    assert other.post(URL, add).status_code == 404
    assert member.post(URL, add | {"stamp": "old"}).status_code == 409
    assert (
        member.post(
            URL, add | {"url": "https://www.liepin.com/job/987654321.shtml"}
        ).status_code
        == 404
    )
    csrf = Client(enforce_csrf_checks=True)
    csrf.cookies.update(member.cookies)
    assert csrf.post(URL, add).status_code == 403
    assert not WebFavorite.objects.exists()
    saved = member.post(URL, add | {"title": "伪造标题"}).json()
    old = WebFavorite.objects.get()
    assert old.title == "杭州产品经理"
    assert "杭州产品经理" not in other.get(URL).content.decode()
    delete = {"action": "remove", "kind": "web", "id": saved["id"]}
    assert other.post(URL, delete).status_code == 404
    undo = {"action": "undo", "token": member.post(URL, delete).json()["undo"]}
    assert other.post(URL, undo).status_code == 409
    old.save(force_insert=True)
    replay()
    assert not WebFavorite.objects.exists()


def test_local_mixed_with_web(member: Client) -> None:
    sync("demo-local")
    owner = User.objects.get(username="reader")
    local = Marker.objects.create(
        owner=owner,
        posting=Posting.objects.filter(source_id="demo-local")[0],
        kind="favorite",
    )
    with patch("jobs.search.web_jobs.search", return_value=web_result("上海主厨")):
        data = member.post("/china/", {"q": "上海主厨"}, follow=True).context
    result = member.post(
        URL,
        {
            "action": "add",
            "search": data["id"],
            "stamp": data["snapshot"],
            "url": data["web"]["items"][0]["url"],
        },
    ).json()
    assert result["total"] == 2
    assert [r["kind"] for r in member.get(URL).context["cards"]] == ["web", "local"]
    removed = member.post(
        URL, {"action": "remove", "kind": "local", "id": local.pk}
    ).json()
    assert removed["total"] == 1 and not Marker.objects.filter(pk=local.pk).exists()
    restored = member.post(URL, {"action": "undo", "token": removed["undo"]}).json()
    assert restored["total"] == 2 and restored["id"] != str(local.pk)
    assert Marker.objects.get().created == local.created
    assert (
        member.post(
            "/api/v1/favorites/" + restored["id"],
            "action=open",
            content_type="application/x-www-form-urlencoded",
        ).status_code
        == 302
    )
    assert len(member.get("/api/v1/favorites").json()["items"]) == 1


def guest_add(client: Client, query: str, url: str) -> str:
    result = web_result(query)
    result["items"][0]["url"] = url
    with patch("jobs.search.web_jobs.search", return_value=result):
        data = client.post("/china/", {"q": query}, follow=True).context
    response = client.post(
        URL,
        {"action": "add", "search": data["id"], "stamp": data["snapshot"], "url": url},
    )
    assert response.status_code == 200
    return str(data["root"])


def test_guest_reopen_remove_and_undo(client: Client) -> None:
    link = "https://www.liepin.com/job/1234567890.shtml"
    root = guest_add(client, "上海主厨", link)
    saved = WebFavorite.objects.get()
    assert saved.owner_id is None
    assert saved.browser and saved.browser != client.cookies[COOKIE].value
    other = Client()
    assert link not in other.get(URL).content.decode()
    delete = {"action": "remove", "kind": "web", "id": saved.pk}
    assert other.post(URL, delete).status_code == 404
    cache.clear()
    reopened = Client()
    reopened.cookies[COOKIE] = client.cookies[COOKIE].value
    assert link in reopened.get(URL).content.decode()
    assert 'aria-pressed="true"' in reopened.get(root).content.decode()
    assert reopened.post(root + "manage/", {"action": "delete"}).status_code == 200
    removed = reopened.post(URL, delete).json()
    assert removed["total"] == 0 and link not in reopened.get(URL).content.decode()
    undo = {"action": "undo", "token": removed["undo"]}
    assert other.post(URL, undo).status_code == 409
    assert reopened.post(URL, undo).json()["total"] == 1
    cache.clear()
    assert link in client.get(URL).content.decode()


def test_login_absorbs_guest_once(client: Client) -> None:
    chef = "https://www.liepin.com/job/1234567890.shtml"
    product = "https://www.liepin.com/job/1234567891.shtml"
    user = User.objects.create_user("owner", password="test-account-only")
    original = WebFavorite.objects.create(owner=user, url=chef, title="账号已有主厨")
    root = guest_add(client, "上海主厨", chef)
    guest_add(client, "杭州产品经理", product)
    outsider = Client()
    guest_add(outsider, "杭州产品经理", product)
    credentials = {"username": "owner", "password": "test-account-only", "next": URL}
    assert (
        client.post("/accounts/login/", credentials | {"password": "wrong"}).status_code
        == 200
    )
    assert len(client.get(URL).context["cards"]) == 2
    page = client.post("/accounts/login/", credentials, follow=True)
    assert "新增 1 个岗位，跳过 1 个重复岗位" in page.content.decode()
    assert "账号已有主厨" in page.content.decode()
    assert WebFavorite.objects.filter(owner=user).count() == 2
    assert WebFavorite.objects.filter(pk=original.pk).exists()
    assert root in page.content.decode()
    assert "已合并 2 个会话" in page.content.decode()
    assert client.get(root).context["web"]["items"][0]["url"] == chef
    assert product in outsider.get(URL).content.decode()
    assert "已合并到" not in client.get(URL).content.decode()
    client.post("/accounts/logout/")
    assert not client.get(URL).context["cards"]
    assert client.get(root).status_code == 404
    User.objects.create_user("next", password="test-account-only")
    client.post("/accounts/login/", credentials | {"username": "next"})
    assert client.get(root).status_code == 404
    assert not client.get(URL).context["cards"]
