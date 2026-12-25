import pytest
from django.core.management import call_command
from django.test import Client

from .test_m1 import post

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("sample_catalog")]


def test_t03_end_to_end(client: Client) -> None:
    call_command("sync_jobs")
    response = post(
        client,
        "searches",
        {
            "spec": {
                "must": {
                    "salary": {
                        "currency": "CNY",
                        "period": "month",
                        "basis": "base",
                        "min": 25000,
                        "compare": "floor",
                    }
                }
            }
        },
    )
    assert response.status_code == 200
    data = response.json()
    assert any(
        x["company"] == "澄川科技" and "14薪" in x["pay"] for x in data["matches"]
    )
    assert any(x["company"] == "蓝屿出行" for x in data["uncertain"])
    assert all(x["company"] != "栖原设计" for x in data["matches"] + data["uncertain"])


def test_mainland(client: Client) -> None:
    r = client.get("/mainland/")
    assert r.status_code == 200
    assert "上海" in r.content.decode()
    assert b"hzrc.com" in r.content


def test_staff_only(client: Client) -> None:
    assert client.get("/admin/jobs/posting/").status_code == 302
