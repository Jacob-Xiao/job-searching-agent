import uuid
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from django.contrib.auth.models import User
from django.test import Client

from .ingestion import samples, sync
from .lifecycle import Page, apply_page, begin, fail, signal
from .models import Posting
from .sources import policy, register
from .test_m1 import post
from .test_m3 import run
from .test_stapply import sample

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("sample_catalog")]


@pytest.fixture
def member(client: Client, settings: Any, tmp_path: Path) -> Client:
    settings.JSA_LEDGER = tmp_path / "deletions.sqlite3"
    client.force_login(User.objects.create_user("member"))
    sync("demo-local")
    sync("demo-remote")
    return client


def save(c: Client, text: str = "数据分析师") -> dict[str, Any]:
    q = run(c, {"text": text})
    resp = post(c, "saved-searches", {"search": q["id"], "revision": 1})
    assert resp.status_code == 201
    return resp.json()


def test_t20(member: Client) -> None:
    client = member
    saved = save(client)
    key = "saved-searches/" + saved["id"]
    assert not saved["events"] and len(saved["progress"]) == 2
    src = register("demo-local")
    rows = samples(src)
    extra = samples(src)[0]
    extra.id = uuid.uuid4()
    extra.external_id = "new"
    extra.facts["requisition"] = "new"
    apply_page(begin(src, "all", True), Page(rows + [extra], snapshot="second"))
    fail(begin(src, "all", True), TimeoutError())
    review = {"action": "review", "revision": 1}
    stale = post(client, key, review).json()
    assert (
        stale["progress"]["demo-local"]["run"] == saved["progress"]["demo-local"]["run"]
    )
    assert not stale["events"] and stale["progress"]["demo-local"]["state"] == "blocked"
    apply_page(begin(src, "all", True), Page(rows + [extra], snapshot="third"))
    fresh = post(client, key, review).json()
    assert [e["kind"] for e in fresh["events"]] == ["new"]
    read = post(
        client,
        key,
        {"action": "read", "revision": 1, "event": fresh["events"][0]["id"]},
    )
    assert read.status_code == 200
    assert post(client, key, review).json()["events"][0]["read"]
    signal(Posting.objects.get(external_id="hz-01"), "closed")
    apply_page(begin(src, "all", True), Page(samples(src) + [extra], snapshot="fourth"))
    for i in range(2):
        assert sorted(
            e["kind"] for e in post(client, key, review).json()["events"]
        ) == ["new", "reopened"]
    updated = run(client, {"text": "杭州"})
    edited = post(
        client,
        key,
        {
            "action": "edit",
            "search": updated["id"],
            "revision": 1,
            "search_revision": 1,
        },
    ).json()
    assert edited["revision"] == 2 and not edited["events"]
    assert post(client, key, review).status_code == 409


def test_t21(member: Client) -> None:
    saved = save(member)
    q = run(member, {"text": "杭州"})
    payload = {"search": q["id"], "job": q["matches"][0]["id"]}
    fav = post(member, "favorites", payload)
    assert fav.status_code == 201
    report = post(member, "feedback", payload | {"kind": "duplicate"})
    assert report.status_code == 201
    other = Client()
    other.force_login(User.objects.create_user("other"))
    for p, r in [
        ("saved-searches", saved),
        ("favorites", fav.json()),
        ("feedback", report.json()),
    ]:
        url = "/api/v1/" + p + "/" + r["id"]
        assert other.delete(url).status_code == 404
        if p != "favorites":
            assert member.delete(url).status_code == 204
            assert member.get(url).status_code == 404
    assert len(member.get("/api/v1/favorites").json()["items"]) == 1
    policy("demo-local", "temporary")
    assert member.get("/api/v1/favorites").json()["items"] == []
    q = run(member, {"text": "杭州"})
    assert (
        post(
            member, "favorites", {"search": q["id"], "job": q["matches"][0]["id"]}
        ).status_code
        == 403
    )


def test_m4_public_fields() -> None:
    from .management.commands.import_stapply import ingest

    item = sample() | {
        "workplace_type": None,
        "description": "要求3年以上工作经验。月基本工资25000-35000元。需现场办公。",
    }
    with patch(
        "jobs.management.commands.import_stapply.download", return_value=([item], {})
    ):
        ingest("pingan", {})
    f = Posting.objects.get().facts
    assert f["experience"] == [{"scope": "general", "min_months": 36}]
    assert f["variants"][0]["salary"]["low"] == 25000
    assert f["variants"][0]["mode"] == "onsite"
    assert str(item["description"]) not in str(f)


def test_qualification_and_schedule(member: Client) -> None:
    from django.core.management import call_command
    from django.utils import timezone

    from .models import SavedSearch
    from .review import review

    src = register("demo-local")
    first = samples(src)
    first[0].facts.pop("profile")
    apply_page(begin(src, "all", True), Page(first, snapshot="unclear"))
    q = run(member, {"spec": {"must": {"employee_min": 500}}})
    assert q["uncertain"]
    saved = post(member, "saved-searches", {"search": q["id"], "revision": 1}).json()
    key = "/api/v1/saved-searches/" + saved["id"]
    sync(src.key)
    call_command("review_saved")
    assert member.get(key).json()["events"] == []
    for i in range(2):
        SavedSearch.objects.update(due=timezone.now())
        call_command("review_saved")
        assert [e["kind"] for e in member.get(key).json()["events"]] == ["qualified"]
    member.delete(key)
    assert not review(uuid.UUID(saved["id"]), 1)


def test_restore_deletion_log(member: Client) -> None:
    from django.core import serializers

    from .models import Marker, SavedSearch
    from .retention import replay

    s = save(member)
    q = run(member, {"text": "杭州"})
    payload = {"search": q["id"], "job": q["matches"][0]["id"]}
    post(member, "favorites", payload)
    report = post(member, "feedback", payload | {"kind": "field"}).json()
    old = serializers.serialize(
        "json", [*SavedSearch.objects.all(), *Marker.objects.all()]
    )
    member.delete("/api/v1/saved-searches/" + s["id"])
    member.delete("/api/v1/feedback/" + report["id"])
    for obj in serializers.deserialize("json", old):
        obj.save()
    assert SavedSearch.objects.exists() and Marker.objects.count() == 2
    replay()
    replay()
    assert not SavedSearch.objects.exists() and Marker.objects.get().kind == "favorite"


def test_no_tracking_and_html(member: Client) -> None:
    policy("demo-local", "temporary")
    policy("demo-remote", "revoked")
    saved = save(member)
    assert not saved["progress"] and not saved["due"]
    assert member.get("/library/").status_code == 200
    assert Client().get("/library/").status_code == 302
    assert Client().get("/api/v1/saved-searches").status_code == 401
    assert Client(enforce_csrf_checks=True).post("/api/v1/feedback").status_code == 403


@pytest.mark.django_db(transaction=True)
def test_role_snapshot_preview(client: Client) -> None:
    from .test_m3 import change

    sync("demo-local")
    q = run(client, {"text": "杭州产品经理"})
    assert change(client, q, "preview", field="role_any")["added"] == 2
    src = register("demo-local")
    extra = samples(src)[0]
    extra.pk = uuid.uuid4()
    extra.external_id = "extra"
    extra.facts["requisition"] = "extra"
    apply_page(begin(src, "more", False), Page([extra]))
    preview = change(client, q, "preview", field="role_any")
    assert preview["added"] == 2 and preview["partial"]


def test_health(member: Client) -> None:
    from io import StringIO

    from django.core.management import call_command

    src = register("demo-local")
    rows = samples(src)
    rows[0].facts.pop("experience")
    apply_page(begin(src, "all", True), Page(rows, snapshot="gap"))
    for _ in range(2):
        fail(begin(src, "all", True), ValueError("HTTP 429"))
    out = StringIO()
    call_command("source_health", stdout=out)
    assert "missing:experience" in out.getvalue() and "two_failures" in out.getvalue()
    assert Posting.objects.filter(status="open").count() == 6


def test_negative_disclosures() -> None:
    from .disclosures import extract

    for d in [
        "不要求现场办公，年薪约50万元。3年以上工作经验优先。",
        "无需坐班。月薪面议。2024年获得经验。",
        "支持混合办公设施。试用期月薪5000元。",
        "工作3年，1年以上工作经验或2年以上工作经验。",
    ]:
        fields = extract({"description": d})
        assert (
            fields["mode"] == "unknown"
            and not fields["salary"]
            and not fields["experience"]
        )


def test_favorite_state_renew_and_access(member: Client) -> None:
    from django.core.management import call_command

    src = register("demo-local")
    q = run(member, {"text": "杭州"})
    job = q["matches"][0]
    assert job["trackable"] and not job["favorite"]
    fav = post(member, "favorites", {"search": q["id"], "job": job["id"]}).json()
    call_command("source_policy", src.key, "renew")
    assert member.get(q["url"]).json()["matches"][0]["favorite"]
    assert member.get(job["detail"]).json()["favorite"]
    result = post(member, "favorites/" + fav["id"], {"action": "open"}).json()
    assert member.get(result["url"]).status_code == 200
    assert member.delete("/api/v1/favorites/" + fav["id"]).status_code == 204
    assert not member.get(q["url"]).json()["matches"][0]["favorite"]
    policy(src.key, "revoked")
    with pytest.raises(ValueError):
        policy(src.key, "renew")


def test_disclosure_flaws() -> None:
    from .disclosures import extract

    data = {
        "salary_min": 18000,
        "salary_max": 25000,
        "salary_period": "MONTH",
        "salary_currency": "CNY",
    }
    assert extract(data)["salary"]["basis"] == "unknown"
    assert extract(data | {"salary_currency": "USD"})["salary"] is None
    assert extract({"description": "最高月基本工资30000元。"})["salary"] is None
    assert extract({"description": "基本月薪9000元/月。"})["salary"]["basis"] == "base"
    assert not extract({"company": "京东方科技集团股份有限公司"})["profile"]["trusted"]
    assert extract({"company": "京东方"})["profile"] is None


def test_html_save_login_csrf(member: Client) -> None:
    from urllib.parse import urlencode

    page = member.post("/", {"q": "杭州"}, follow=True)
    assert "保存这组条件" in page.content.decode()
    handle = page.request["PATH_INFO"].split("/")[2]
    form = member.post(
        "/api/v1/saved-searches",
        urlencode({"search": handle, "revision": 1}),
        content_type="application/x-www-form-urlencoded",
        follow=True,
    )
    assert "立即复查" in form.content.decode()
    assert member.post("/accounts/logout/").status_code == 302
    assert member.get("/accounts/login/").status_code == 200


def test_individual_review_gate() -> None:
    from .management.commands.import_stapply import ingest

    with (
        patch(
            "jobs.management.commands.import_stapply.download",
            return_value=([sample()], {"sha256": "changed"}),
        ),
        pytest.raises(ValueError, match="individual entry checks required"),
    ):
        ingest("beisen", {})
    assert not Posting.objects.exists()


def test_unchecked_individual_source_write() -> None:
    from .models import Source

    src: Source = register("stapply-beisen")
    row = samples(register("demo-local"))[0]
    row.source = src
    row.link = "https://sample.zhiye.com/portal/detail?jobAdId=" + str(uuid.uuid4())
    row.attribution_url = "https://www.stapply.ai/terms"
    row.valid_until = src.expires_at
    with pytest.raises(ValueError):
        apply_page(begin(src, "CN-five-cities", False), Page([row]))


def test_restore_prior_to_registration(member: Client) -> None:
    from .models import Source
    from .retention import replay
    from .sources import allowed

    policy("demo-remote", "revoked")
    Source.objects.filter(pk="demo-remote").delete()
    replay()
    assert not allowed(register("demo-remote"), "fetch")


def test_anonymous_handle_after_login(member: Client) -> None:
    other = Client()
    q = run(other, {"text": "杭州"})
    assert (
        post(member, "saved-searches", {"search": q["id"], "revision": 1}).status_code
        == 404
    )
    assert (
        post(
            member,
            "feedback",
            {"search": q["id"], "job": q["matches"][0]["id"], "kind": "expired"},
        ).status_code
        == 404
    )
