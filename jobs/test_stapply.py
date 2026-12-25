from typing import Any
from unittest.mock import patch

import pytest
from django.test import Client
from django.utils import timezone

from .models import Posting
from .sources import policy
from .test_m1 import post

pytestmark = pytest.mark.django_db


def sample() -> dict[str, Any]:
    return {
        "url": "https://talent.pingan.com/recruit/position.html?positionId=" + "A" * 32,
        "location": "上海市, CN",
        "country_iso": "CN",
        "workplace_type": "hybrid",
        "company": "Ping An",
        "title": "Java 开发",
        "is_stale": False,
        "employment_type": "FULL_TIME",
        "fetched_at": timezone.now().isoformat(),
        "posted_at": timezone.now().isoformat(),
        "ats_type": "pingan",
    }


def test_file_policy(client: Client) -> None:
    from jobs.management.commands.import_stapply import ingest
    from jobs.stapply import select

    entry = sample()
    assert select("pingan", entry) is not None
    for wrong in [
        {"url": entry["url"] + "&next=bad"},
        {"country_iso": "US"},
        {"is_stale": True},
        {"workplace_type": "remote"},
        {"location": "全国"},
        {"fetched_at": "2023-01-02"},
    ]:
        assert select("pingan", entry | wrong) is None
    with patch(
        "jobs.management.commands.import_stapply.download", return_value=([entry], {})
    ) as fetch:
        ingest("pingan", {})
        policy("stapply-pingan", "pause")
        ingest("pingan", {})
        assert fetch.call_count == 1
    assert Posting.objects.count() == 1
    job = post(client, "searches", {"scope": "china", "text": "上海"}).json()[
        "matches"
    ][0]
    assert "Stapply" in job["attribution"]
    assert client.get(job["entry"])["Location"] == entry["url"]
    policy("stapply-pingan", "revoked")
    assert client.get(job["entry"]).status_code == 404
