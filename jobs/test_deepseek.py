import json
from unittest.mock import MagicMock

import pytest
from django.test import Client

from .contracts import parse
from .natural import Clarify

QUERY = "想在魔都做数据分析师"


def reply(source: str = "魔都", target: str = "上海") -> bytes:
    content = json.dumps(
        {"decision": "ready", "aliases": [{"source": source, "target": target}]}
    )
    choice = {"finish_reason": "stop", "message": {"content": content}}
    return json.dumps({"choices": [choice]}).encode()


@pytest.fixture
def api(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    monkeypatch.setattr("jobs.deepseek._used", 0)
    monkeypatch.setenv("JSA_DEEPSEEK_LIMIT", "20")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-only")
    connection = MagicMock()
    response = connection.getresponse.return_value
    response.status = 200
    response.read.return_value = reply()
    monkeypatch.setattr("http.client.HTTPSConnection", lambda *a, **kw: connection)
    return connection


def test_alias(api: MagicMock) -> None:
    spec = parse({"text": QUERY})
    assert spec.must.role_any == ["data_analyst"]
    assert [w.city_any for w in spec.must.work_options_any] == [["CN-Shanghai"]]
    api.request.assert_called_once()
    body = json.loads(api.request.call_args.kwargs["body"])
    assert body["messages"][-1] == {"role": "user", "content": QUERY}
    assert "test-only" not in str(body)
    api.close.assert_called_once()


def test_offline_paths(api: MagicMock, monkeypatch: pytest.MonkeyPatch) -> None:
    assert parse({"text": "杭州"}).must.work_options_any
    assert parse({"spec": {"must": {"role_any": ["QA"]}}}).must.role_any == ["QA"]
    parse({"text": "邮箱 a@example.com 数据分析师"})
    parse({"text": "电话 13800138000 数据分析师"})
    monkeypatch.delenv("JSA_DEEPSEEK_LIMIT")
    assert not parse({"text": QUERY}).must.work_options_any
    monkeypatch.setenv("JSA_DEEPSEEK_LIMIT", "20")
    monkeypatch.delenv("DEEPSEEK_API_KEY")
    assert not parse({"text": QUERY}).must.work_options_any
    api.request.assert_not_called()


@pytest.mark.parametrize(
    "payload",
    [b"not json", b"{}", reply("纽约"), reply(target="https://example.org")],
)
def test_bad_reply(api: MagicMock, payload: bytes) -> None:
    api.getresponse.return_value.read.return_value = payload
    assert not parse({"text": QUERY}).must.work_options_any
    api.request.assert_called_once()


def test_failure_and_limit(api: MagicMock, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JSA_DEEPSEEK_LIMIT", "1")
    api.getresponse.side_effect = TimeoutError
    for _ in range(2):
        assert parse({"text": QUERY}).must.role_any == ["data_analyst"]
    api.request.assert_called_once()


def test_keep_constraints(api: MagicMock) -> None:
    spec = parse({"text": QUERY + "，必须 Python 或 Go，最好有 SQL"})
    assert spec.must.skills_any == [["python", "go"]]
    assert spec.prefer[0].field == "skill" and spec.prefer[0].value == "sql"
    api.getresponse.return_value.read.return_value = reply("不要北京")
    with pytest.raises(Clarify):
        parse({"text": "不要北京，后端"})
    api.getresponse.return_value.read.return_value = reply("数据分析师岗位")
    assert parse({"text": "数据分析师岗位"}).must.role_any == ["data_analyst"]


def test_no_redirect(api: MagicMock) -> None:
    api.getresponse.return_value.status = 307
    assert not parse({"text": QUERY}).must.work_options_any
    api.request.assert_called_once()
    api.getresponse.return_value.read.assert_not_called()


@pytest.mark.django_db
def test_views(api: MagicMock, client: Client) -> None:
    assert "DeepSeek" in client.get("/").content.decode()
    data = client.post(
        "/api/v1/intents", {"text": QUERY}, content_type="application/json"
    ).json()
    assert data["spec"]["must"]["work_options_any"] == [{"city_any": ["CN-Shanghai"]}]
    page = client.post("/", {"q": QUERY}, follow=True)
    assert page.status_code == 200 and "上海" in page.content.decode()
    assert client.post("/", {"mode": "form", "role": "QA"}).status_code == 302
    assert api.request.call_count == 2
