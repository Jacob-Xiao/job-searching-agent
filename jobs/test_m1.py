from typing import Any

import pytest
from django.core.management import call_command
from django.db import connection
from django.test import Client

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("sample_catalog")]


def post(client: Client, endpoint: str, data: dict[str, Any]) -> Any:
    return client.post("/api/v1/" + endpoint, data, content_type="application/json")


def test_home(client: Client) -> None:
    assert connection.vendor == "postgresql"
    assert client.get("/").status_code == 200


@pytest.mark.parametrize(
    ("text", "field", "value"),
    [
        ("数据分析师", "role_any", ["data_analyst"]),
        ("杭州", "work_options_any", [{"city_any": ["CN-Hangzhou"]}]),
        ("熟悉 Excel 的岗位", "skills_all", ["excel"]),
    ],
)
def test_single(client: Client, text: str, field: str, value: list[Any]) -> None:
    response = post(client, "intents", {"text": text})
    assert response.status_code == 200
    spec = response.json()["spec"]
    assert spec["must"] == {field: value}
    assert not spec.get("prefer")
    call_command("sync_jobs")
    search = post(client, "searches", {"spec": spec}).json()
    assert search["matches"]
    assert all(row["attribution"] for row in search["matches"])


def test_scope(client: Client) -> None:
    call_command("sync_jobs")
    response = post(client, "searches", {"text": "杭州"})
    assert response.status_code == 200
    saved = response.json()
    job = saved["matches"][0]
    for path in [saved["url"], job["detail"], job["entry"]]:
        assert client.get(path).status_code == 200
        assert Client().get(path).status_code == 404
    call_command("source_policy", "demo-local", "revoked")
    call_command("sync_jobs")
    assert client.get(job["entry"]).status_code == 404
    assert client.get(job["detail"]).status_code == 404
    assert client.get(saved["url"]).json()["matches"] == []
