import json
from unittest.mock import MagicMock

import pytest
from django.core.management import call_command
from django.test import Client
from django.utils import timezone

from .job_details import SITES, Detail
from .models import Posting
from .sources import CATALOG, DEMO
from .test_m1 import post

pytestmark = pytest.mark.django_db
URL = "https://www.liepin.com/job/1234567890.shtml"
HOTEL = "https://careers.marriott.com/kitchen-chef/job/P1-1234567-0"
ZHAOPIN = "https://www.zhaopin.com/jobdetail/CC123J456.htm"


@pytest.fixture
def online(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    monkeypatch.setenv("JSA_WEB_LIMIT", "50")
    monkeypatch.setenv("JSA_DEEPSEEK_LIMIT", "0")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    monkeypatch.setattr("jobs.web_jobs._used", 0)
    monkeypatch.setattr("jobs.web_jobs.verify", lambda url: Detail("unavailable"))
    conn = MagicMock()
    conn.getresponse.return_value.status = 200
    rows = [
        {
            "url": URL + "#1",
            "title": "【上海 西餐主厨招聘】",
            "summary": "secret",
        },
        {"url": URL, "title": "【上海 西餐主厨招聘】"},
        {"url": HOTEL, "title": "Chef de Cuisine", "summary": "Shanghai Hotel"},
        {
            "url": "https://www.liepin.com/job/12345678.shtml",
            "title": "北京主厨",
        },
        {
            "url": "https://www.liepin.com/job/12345679.shtml",
            "title": "上海副主厨",
        },
        {
            "url": "https://www.liepin.com/job/12345670.shtml",
            "title": "上海主厨",
            "summary": "职位已关闭",
        },
        {"url": "https://www.liepin.com/city-sh/", "title": "上海主厨招聘网"},
        {
            "url": "https://www.liepin.com.evil.org/job/123.shtml",
            "title": "上海主厨",
        },
        {
            "url": "https://www.liepin.com@127.0.0.1/job/123.shtml",
            "title": "上海主厨",
        },
        {"url": "javascript:alert(1)", "title": "上海主厨"},
        {
            "url": "https://www.liepin.com/job/12345671.shtml",
            "title": "上海主厨",
            "date": "2000-01-01",
        },
    ]
    for row in rows:
        row.setdefault("date", timezone.localdate().isoformat())
    conn.getresponse.return_value.read.return_value = json.dumps(
        {"results": rows}
    ).encode()
    monkeypatch.setattr("http.client.HTTPSConnection", lambda *a, **kw: conn)
    return conn


def test_real_default(client: Client) -> None:
    assert "演示岗位" not in client.get("/").content.decode()
    assert not set(DEMO).intersection(CATALOG)
    call_command("sync_jobs")
    assert not Posting.objects.exists()
    assert (
        post(client, "searches", {"scope": "demo", "text": "上海"}).status_code == 422
    )


def test_location_outside_title(client: Client, online: MagicMock) -> None:
    online.getresponse.return_value.read.return_value = json.dumps(
        {
            "results": [
                {
                    "title": "徽菜餐厅诚聘厨师长",
                    "summary": "- 上海 闵行区",
                    "date": timezone.localdate().isoformat(),
                    "url": ZHAOPIN,
                }
            ]
        }
    ).encode()
    web = post(client, "searches", {"text": "上海主厨"}).json()["web"]
    assert [item["url"] for item in web["items"]] == [ZHAOPIN]
    assert web["items"][0]["location"] == "上海"
    assert len(web["platforms"]) == 8


def test_one_request_per_site(client: Client, online: MagicMock) -> None:
    post(client, "searches", {"text": "上海主厨"})
    queries = [
        json.loads(call.kwargs["body"])["query"]
        for call in online.request.call_args_list
    ]
    assert len(queries) == len(SITES)
    assert all(q.count("site:") == 1 for q in queries)
    assert all(sum(f"site:{site} " in q for q in queries) == 1 for site in SITES)


def test_shanghai_chef(client: Client, online: MagicMock) -> None:
    data = post(client, "searches", {"text": "上海主厨"}).json()
    assert data["scope"] == "china"
    assert [r["url"] for r in data["web"]["items"]] == [URL, HOTEL]
    assert "secret" not in str(data)
    assert data["total"] == 0 and not Posting.objects.exists()
    assert client.get(data["url"]).json()["web"] == data["web"]
    assert Client().get(data["url"]).status_code == 404
    assert online.request.call_count == len(SITES)
    assert online.request.call_args.args == ("POST", "/v1/tools/search")
    body = json.loads(online.request.call_args.kwargs["body"])
    assert "上海" in body["query"] and "主厨" in body["query"]
    page = client.post("/", {"q": "上海主厨"}, follow=True).content.decode()
    assert URL in page and HOTEL in page and "联网" in page
    assert "各平台搜索统计" in page and "重复链接" in page and "职级不符" in page
    assert "核验尝试" in page
    assert sum(s["attempted"] for s in data["web"]["platforms"]) == 3
    assert all(name in page for name, _ in SITES.values())
    assert "原站详情待核实" in page
    assert "当前样本中没有匹配岗位" not in page and "当前没有可用来源" not in page


def test_other_role_and_edit(client: Client, online: MagicMock) -> None:
    online.getresponse.return_value.read.return_value = json.dumps(
        {
            "results": [
                {
                    "url": URL,
                    "title": "【北京 数据分析师招聘】",
                    "date": timezone.localdate().isoformat(),
                }
            ]
        }
    ).encode()
    d = post(client, "searches", {"text": "北京数据分析师"}).json()
    assert d["web"]["items"][0]["url"] == URL
    payload = json.loads(online.request.call_args.kwargs["body"])
    assert "北京" in payload["query"] and "数据分析师" in payload["query"]
    result = client.post(
        d["url"],
        {"action": "edit", "base_revision": 1, "text": "只看上海"},
        content_type="application/json",
    ).json()
    assert result["web"]["items"] == []
    assert online.request.call_count == 2 * len(SITES)


def test_local_only(client: Client, online: MagicMock) -> None:
    post(client, "intents", {"text": "上海主厨"})
    post(client, "searches", {"spec": {"must": {"role_any": ["主厨"]}}})
    client.post("/", {"mode": "form", "role": "主厨", "city": "CN-Shanghai"})
    post(client, "searches", {"text": "上海主厨，电话13800138000"})
    post(client, "searches", {"text": "上海主厨", "scope": "live"})
    online.request.assert_not_called()


def test_timeout_limit(
    client: Client, online: MagicMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("jobs.web_jobs._used", 0)
    monkeypatch.setenv("JSA_WEB_LIMIT", "1")
    online.getresponse.side_effect = TimeoutError
    for status in ("failed", "limited"):
        d = post(client, "searches", {"text": "上海主厨"}).json()
        assert d["web"]["status"] == status and d["web"]["items"] == []
        assert d["spec"]["must"]["work_options_any"][0]["city_any"] == ["CN-Shanghai"]
    online.request.assert_called_once()
