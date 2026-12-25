import uuid
from datetime import timedelta
from typing import Any
from unittest.mock import patch

import pytest
from django.test import Client
from django.utils import timezone

from .ingestion import samples, sync
from .lifecycle import Page, apply_page, begin, signal
from .models import Posting
from .sources import policy, register
from .test_m1 import post

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("sample_catalog")]
TEXT = "我有 3 年后端经验，想找上海或杭州的 Python 后端，全职，月基本工资至少 25K 人民币，必须用 Python，最好有 FastAPI，公司 500 人以上优先，不接受外包用工。"


def run(client: Client, data: dict[str, Any]) -> dict[str, Any]:
    r = post(client, "searches", data)
    assert r.status_code == 200
    return r.json()


def change(client: Client, d: dict[str, Any], action: str, **kw: Any) -> dict[str, Any]:
    r = client.post(
        d["url"],
        {"base_revision": d["revision"], "action": action, **kw},
        content_type="application/json",
    )
    assert r.status_code == 200
    return r.json()


def test_intents(client: Client) -> None:
    d = post(client, "intents", {"text": "上海线下或中国大陆全远程"})
    assert d.status_code == 200
    w = d.json()["spec"]["must"]["work_options_any"]
    assert (
        len(w) == 2 and w[0]["city_any"] == ["CN-Shanghai"] and w[1]["country"] == "CN"
    )
    assert d.json()["evidence"]["work_options_any"]
    for text in (
        "30K",
        "上海后端，30K",
        "不接受外包",
        "上海，必须 Python，不要 Python",
    ):
        bad = post(client, "intents", {"text": text})
        assert bad.status_code == 422 and bad.json()["clarifications"]
    data = run(client, {"text": "Python 或 Go，且 SQL"})
    assert data["spec"]["must"]["skills_any"] == [["python", "go"]]
    assert data["spec"]["must"]["skills_all"] == ["sql"]


def test_t02(client: Client) -> None:
    from .facts import monthly

    src = register("demo-local")
    fixtures = samples(src)
    for i, item in enumerate(fixtures):
        item.title = "Python 后端工程师"
        item.company = "甲乙丙丁"[i]
        item.skills = ["python"] + ([] if i else ["fastapi"])
        item.city = ["CN-Shanghai", "CN-Hangzhou"][i % 2]
        item.facts.update(
            employment="full_time",
            engagement="direct",
            variants=[
                {
                    "city": item.city,
                    "mode": "onsite",
                    "salary": monthly(["26-35K", "25-30K", "20-30K", "35-45K"][i]),
                }
            ],
            experience=[{"scope": "backend", "min_months": [36, 24, 36, 60][i]}],
        )
        if i == 1:
            item.facts.pop("profile")
        else:
            item.facts["profile"].update(low=800, high=2000)
    apply_page(begin(src, "all", True), Page(fixtures, snapshot="a"))
    d = run(client, {"text": TEXT})
    assert [x["company"] for x in d["matches"]] == ["甲", "乙"]
    assert [x["company"] for x in d["uncertain"]] == ["丙"]
    assert (
        d["funnel"]["excluded"] == 1
        and d["matches"][0]["score"] > d["matches"][1]["score"]
    )
    e = change(client, d, "edit", text="只看上海，把规模改为必须至少 500 人")
    assert e["revision"] == 2 and len(e["matches"]) == 1 and len(e["uncertain"]) == 1
    assert e["spec"]["candidate"] == d["spec"]["candidate"]
    assert (
        client.post(
            d["url"],
            {"action": "undo", "base_revision": 1},
            content_type="application/json",
        ).status_code
        == 409
    )
    f = change(client, e, "undo")
    assert f["revision"] == 3 and f["spec"]["must"] == d["spec"]["must"]
    g = change(client, f, "edit", text="公司至少 500 人")
    assert len(g["matches"]) == 1 and len(g["uncertain"]) == 2


def test_t17(client: Client) -> None:
    sync("demo-local")
    original = run(client, {"text": "产品经理，月基本工资至少25K人民币"})
    assert original["status"] == "empty"
    preview = change(client, original, "preview", field="salary")
    assert preview["added"] == 1
    assert client.get(original["url"]).json()["status"] == "empty"
    assert len(change(client, original, "remove", field="salary")["matches"]) == 1


def test_snapshot(client: Client) -> None:
    src = register("demo-local")

    now = timezone.now()

    def load(n: int) -> None:
        rows = []
        for i in range(n):
            row = samples(src)[0]
            row.pk = uuid.uuid4()
            row.external_id = str(i)
            row.facts["requisition"] = str(i)
            if i:
                row.facts["posted_at"] = (now - timedelta(days=30 - i)).isoformat()
            rows.append(row)
        apply_page(begin(src, "all", True), Page(rows, snapshot=str(n)))

    load(16)
    d = run(client, {"spec": {"must": {"skills_all": ["sql"]}, "sort": "published"}})
    assert len(d["matches"]) == 10 and d["next_cursor"]
    second = client.get(d["url"], {"cursor": d["next_cursor"]}).json()
    assert len(second["matches"]) == 6 and second["matches"][-1]["published"] is None
    load(17)
    victim = Posting.objects.get(external_id="4")
    signal(victim, "410")
    late = client.get(d["url"], {"cursor": d["next_cursor"]}).json()
    assert late["updates"] and len(late["matches"]) == 5
    assert not {r["id"] for r in late["matches"]} & {r["id"] for r in d["matches"]}
    new = change(client, d, "refresh")
    assert new["matches"][0]["id"] == str(Posting.objects.get(external_id="16").pk)
    assert client.get(d["url"], {"cursor": d["next_cursor"]}).status_code == 409
    assert Client().get(d["url"]).status_code == 404
    policy(src.key, "revoked")
    assert not client.get(d["url"]).json()["matches"]


def test_t13_and_supplement(client: Client) -> None:
    assert run(client, {"scope": "live", "text": "远程"})["status"] == "uncovered"
    src = register("himalayas")
    src.last_error = "TimeoutError"
    src.save()
    d = run(client, {"scope": "live", "text": "远程"})
    assert d["status"] == "unavailable"
    with patch("jobs.supplement.fetch_slice", return_value="partial"):
        assert change(client, d, "supplement")["supplement"] == "partial"
    sync("demo-local")
    assert run(client, {"text": "不存在的岗位", "scope": "demo"})["status"] == "empty"
