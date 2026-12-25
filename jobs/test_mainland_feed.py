from typing import Any
from unittest.mock import patch

import pytest
from django.test import Client

from .ingestion import sync
from .models import Posting
from .sources import policy
from .test_m1 import post

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("sample_catalog")]
LINK = "https://portal.careers.hsbc.com/careers/job/1234567"


def feed() -> dict[str, Any]:
    return {
        "x-rights": 'Free to redistribute with attribution: "Data by YubHub (https://yubhub.co)"',
        "x-facet": {"type": "city", "slug": "beijing", "count": 1},
        "jobs": [
            {
                "identifier": {"value": "job_001"},
                "title": "Data Analyst",
                "description": "NOT STORED",
                "url": LINK,
                "x-apply-url": LINK,
                "x-work-arrangement": "onsite",
                "hiringOrganization": {"name": "Example"},
                "jobLocation": {
                    "address": {"addressCountry": "CN", "addressLocality": "Beijing"}
                },
                "x-skills-required": ["SQL", "Python"],
                "x-skills-preferred": ["Go"],
            }
        ],
    }


def test_china_end_to_end(client: Client) -> None:
    assert client.get("/china/").status_code == 200
    with patch("jobs.yubhub.read_feed", return_value=feed()) as read:
        assert sync("yubhub-beijing") == 1
        assert sync("yubhub-beijing") == 0
        assert read.call_count == 1
    row = Posting.objects.get()
    assert "NOT STORED" not in str(vars(row)) and "Go" not in row.skills
    data = post(client, "searches", {"scope": "china", "text": "北京"}).json()
    assert len(data["matches"]) == 1
    item = data["matches"][0]
    assert "Data by YubHub" in item["attribution"]
    assert client.get(item["entry"])["Location"] == LINK
    assert (
        post(client, "searches", {"scope": "demo", "text": "北京"}).json()["matches"]
        == []
    )
    assert b"Data by YubHub" in client.get("/china/").content
    policy("yubhub-beijing", "revoked")
    assert client.get(item["entry"]).status_code == 404
    assert not Posting.objects.exists()


def test_repeated_destination(client: Client) -> None:
    example = feed()
    example["jobs"].append(example["jobs"][0] | {"identifier": {"value": "job_002"}})
    example["x-facet"]["count"] = 2
    with patch("jobs.yubhub.read_feed", return_value=example):
        assert sync("yubhub-beijing") == 2
    data = post(client, "searches", {"scope": "china", "text": "北京"}).json()
    assert len(data["matches"]) == 1
    assert len(data["matches"][0]["entries"]) == 1
    assert data["sources"][0]["count"] == 1
    assert "creativecommons.org/licenses/by/4.0/" in data["matches"][0]["license"]


def test_admission_filter() -> None:
    from .yubhub import accepted, legal

    report = feed()
    assert legal(report, "beijing")
    assert not legal(report | {"x-rights": ""}, "beijing")
    assert not legal(report, "shanghai")
    job = report["jobs"][0]
    assert accepted(job, "beijing")
    assert not legal(report | {"x-facet": ["unexpected"]}, "beijing")
    assert not accepted(job | {"jobLocation": [job["jobLocation"]]}, "beijing")
    assert not accepted(job | {"validThrough": "2001-01-01"}, "beijing")
    assert not accepted(job, "shanghai")
    assert not accepted(job | {"x-work-arrangement": "remote"}, "beijing")
    for url in (
        "https://127.0.0.1/apply",
        LINK + "?next=bad",
        LINK.replace(".com/", ".com.bad/"),
        "javascript:alert(1)",
    ):
        assert not accepted(job | {"url": url, "x-apply-url": url}, "beijing")


def test_license_change_purges_only_this_board() -> None:
    from jobs.models import Source

    sync("demo-local")
    with patch("jobs.yubhub.read_feed", return_value=feed()):
        sync("yubhub-beijing")
    Source.objects.filter(pk="yubhub-beijing").update(checked_at=None)
    with (
        patch("jobs.yubhub.read_feed", return_value=feed() | {"x-rights": ""}),
        pytest.raises(PermissionError),
    ):
        sync("yubhub-beijing")
    assert not Posting.objects.filter(source_id="yubhub-beijing").exists()
    assert Source.objects.get(pk="yubhub-beijing").mode == "revoked"
    assert Posting.objects.filter(source_id="demo-local").count() == 4
