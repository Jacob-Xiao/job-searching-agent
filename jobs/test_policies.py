import json
from datetime import timedelta
from typing import Any
from unittest.mock import patch

import pytest
from django.contrib.sessions.models import Session
from django.core.management import call_command
from django.test import Client
from django.utils import timezone

from .ingestion import commit, fetch, register, sync
from .models import Posting, Source, SyncRun
from .sources import LIVE, allowed, policy
from .test_m1 import post

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("sample_catalog")]


def test_browser_post() -> None:
    browser = Client(enforce_csrf_checks=True)
    home = browser.get("/")
    assert home.headers["Referrer-Policy"] == "same-origin"
    assert b'name="referrer" content="same-origin"' in home.content
    fields = {"q": "杭州", "csrfmiddlewaretoken": browser.cookies["csrftoken"].value}
    assert (
        browser.post("/", fields, HTTP_ORIGIN="https://outside.invalid").status_code
        == 403
    )
    page = browser.post("/", fields, HTTP_ORIGIN="http://testserver", follow=True)
    assert page.status_code == 200
    assert "杭州" in page.content.decode()


def test_temporary_and_revoked(client: Client) -> None:
    call_command("sync_jobs")
    policy("demo-remote", "temporary")
    before = SyncRun.objects.count()
    assert sync("demo-remote") == 0
    assert SyncRun.objects.count() == before
    data = post(client, "searches", {"text": "远程"}).json()
    item = data["matches"][0]
    assert item["temporary"]
    assert client.get(item["detail"]).status_code == 200
    assert client.get(item["entry"]).status_code == 200
    assert not Posting.objects.filter(remote=True).exists()
    assert set(Session.objects.get().get_decoded()) == {"scope_id"}
    policy("demo-remote", "revoked")
    assert client.get(item["entry"]).status_code == 404
    assert client.get(data["url"]).json()["matches"] == []
    assert Posting.objects.count() == 4


def test_stale_writer_and_pause(client: Client) -> None:
    call_command("sync_jobs")
    assert sync("demo-local") == 4
    assert Posting.objects.count() == 6
    source = Source.objects.get(pk="demo-local")
    assert not allowed(source, "export")
    run = SyncRun.objects.create(source=source, version=source.policy_version)
    rows = fetch(source)
    policy(source.key, "pause")
    assert sync(source.key) == 0
    assert len(post(client, "searches", {"text": "杭州"}).json()["matches"]) == 2
    with pytest.raises(PermissionError):
        commit(run, rows)
    policy(source.key, "revoked")
    policy(source.key, "store")
    policy(source.key, "resume")
    with pytest.raises(PermissionError):
        commit(run, rows)
    assert not Posting.objects.filter(source=source).exists()


def mock_row() -> dict[str, Any]:
    url = "https://himalayas.app/companies/example/jobs/sales"
    return {
        "title": "Sales Manager",
        "companyName": "Example",
        "guid": url,
        "applicationLink": url + "?utm_source=api",
        "locationRestrictions": ["China"],
        "timezoneRestrictions": [8],
        "expiryDate": int(timezone.now().timestamp()) + 7200,
        "description": "Not for persistence",
    }


def test_live_adapter(client: Client) -> None:
    row = mock_row()
    bad = [
        row | {k: v}
        for k, v in [
            ("locationRestrictions", ["US"]),
            ("expiryDate", 1),
            ("applicationLink", "https://example.invalid"),
            ("title", "<script>"),
        ]
    ]
    with patch("jobs.himalayas.page", return_value=([row, *bad], {"age": "300"})):
        assert sync(LIVE) == 1
    saved = Posting.objects.get()
    assert saved.valid_until - saved.checked_at == timedelta(seconds=3300)
    assert "Not for persistence" not in str(vars(saved))
    assert post(client, "searches", {"text": "远程"}).json()["matches"] == []
    item = post(client, "searches", {"scope": "live", "text": "远程"}).json()[
        "matches"
    ][0]
    assert item["source_url"] == row["guid"]
    assert item["attribution"] == "Himalayas"
    assert client.get(item["entry"])["Location"] == row["applicationLink"]
    with patch("jobs.himalayas.page", return_value=([], {})), pytest.raises(ValueError):
        sync(LIVE)
    assert Posting.objects.count() == 1
    assert SyncRun.objects.filter(state="failed").count() == 1
    policy(LIVE, "revoked")
    with patch("jobs.himalayas.page", side_effect=AssertionError):
        assert sync(LIVE) == 0
    assert not Posting.objects.exists()
    assert client.get(item["entry"]).status_code == 404


def test_expired_source(client: Client) -> None:
    call_command("sync_jobs")
    source = register("demo-local")
    source.expires_at = timezone.now() - timedelta(seconds=1)
    source.save()
    assert sync("demo-local") == 0
    assert not Posting.objects.filter(source=source).exists()
    assert post(client, "searches", {"text": "杭州"}).json()["matches"] == []
    policy(source.key, "resume")
    assert sync(source.key) == 0
    policy(source.key, "store")
    assert sync(source.key) == 4


def test_user_switch(client: Client) -> None:
    from django.contrib.auth.models import User

    call_command("sync_jobs")
    first = User.objects.create_user(username="first")
    client.force_login(first)
    data = post(client, "searches", {"text": "远程"}).json()
    assert client.get(data["url"]).status_code == 200
    client.force_login(User.objects.create_user(username="second"))
    assert client.get(data["url"]).status_code == 404
    assert client.get(data["matches"][0]["entry"]).status_code == 404


@pytest.mark.live
def test_public_feed_contract() -> None:
    from .himalayas import valid_pair

    source = register(LIVE)
    rows = fetch(source)
    assert rows
    assert all(valid_pair(row.attribution_url, row.link) for row in rows)
    assert all(row.remote and row.valid_until > timezone.now() for row in rows)
    assert not Posting.objects.exists()


@pytest.mark.parametrize(
    "data",
    [
        None,
        {},
        {"text": " "},
        {"text": "杭州", "spec": {}},
        {"text": "30K"},
        {"spec": {"revision": True, "must": {"role_any": ["x"]}}},
        {"spec": {"must": {"salary": 20000}}},
        {"spec": {"must": {"skills_all": "Excel"}}},
        {"spec": {"must": {"work_options_any": [{}]}}},
    ],
)
def test_bad_input(client: Client, data: Any) -> None:
    assert (
        client.post(
            "/api/v1/intents",
            data=json.dumps(data),
            content_type="application/json",
        ).status_code
        == 422
    )


def test_form_and_results(client: Client) -> None:
    call_command("sync_jobs")
    page = client.post(
        "/",
        {"mode": "form", "role": "数据分析师", "city": "CN-Hangzhou", "skill": "sql"},
        follow=True,
    )
    assert page.status_code == 200
    assert "澄川科技" in page.content.decode()
    assert "蓝屿出行" not in page.content.decode()
    assert "no-store" in page.headers["Cache-Control"]
    for q, size in (("数据分析师", 3), ("杭州", 2), ("熟悉 Excel 的岗位", 4)):
        assert len(post(client, "searches", {"text": q}).json()["matches"]) == size
