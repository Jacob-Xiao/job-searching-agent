import json
from datetime import timedelta
from typing import Any
from unittest.mock import patch

import pytest
from django.test import Client
from django.utils import timezone

from .disclosures import extract
from .models import Posting
from .sources import CATALOG
from .stapply import select
from .test_stapply import sample


@pytest.mark.parametrize(
    ("text", "scope"),
    [
        ("Minimum qualifications: 3+ years of work experience.", "general"),
        (
            "Requirements: At least 3 years of experience in software development.",
            "development",
        ),
        ("Requirements: 3 years of experience in sales.", "role_specific"),
        ("3年以上相关工作经验。", "role_specific"),
        ("Preferred qualifications: 3 years of work experience.", None),
        ("No need for 3 years of work experience.", None),
        ("3 years of work experience preferred.", None),
        ("3 years of experience or equivalent education", None),
        ("3-5 years of experience in sales.", None),
        ("本科3年以上工作经验，硕士1年以上工作经验", None),
        ("3年以上工作经验或在读硕士", None),
        ("2.3 years of work experience.", None),
        ("3 years of work experience and 2 years of Python", None),
    ],
)
def test_experience_boundary(text: str, scope: str | None) -> None:
    r = extract({"description": text})
    assert r["experience"] == ([{"scope": scope, "min_months": 36}] if scope else [])
    assert bool(r["proof"].get("experience")) == bool(scope)


def test_province() -> None:
    rec: dict[str, Any] = sample()
    rec["location"] = "Guangzhou, Guangdong, China"
    assert (select("pingan", rec) or {}).get("city") == "CN-Guangzhou"
    for city in (
        "Guangzhou, Zhejiang, China",
        "Shanghai, SD, China",
        "Shenzhen, Guangzhou, China",
    ):
        rec["location"] = city
        assert select("pingan", rec) is None


def test_public_partner_registered() -> None:
    assert "jobsweep-cn" in CATALOG


@pytest.mark.django_db
def test_approved_preview(client: Client) -> None:
    from . import partners
    from .ingestion import sync
    from .sources import allowed, policy, register
    from .test_m1 import post

    now = timezone.now()
    url = "https://jobs.smartrecruiters.com/Test/123-full-time"
    raw = {
        "locations": [{"country": "CN", "city": "Shanghai"}],
        "title": "数据分析师",
        "company": "测试",
        "apply_url": url,
        "posted_at": now.isoformat(),
        "location_count": 1,
        "remote": "onsite",
        "status": "active",
        "salary_min": "20000",
        "salary_max": "30000",
        "salary_currency": "CNY",
        "salary_period": "month",
    }
    key = partners.SWEEP
    src = register(key)
    digest = partners.signature([url, "数据分析师", "测试", "20000", "30000", "month"])
    with (
        patch.object(partners, "UNTIL", now + timedelta(hours=2)),
        patch.dict(partners.APPROVED, {key: {digest}}),
        patch.object(
            partners,
            "read",
            return_value=json.dumps({"items": [raw], "complete": True}).encode(),
        ) as read,
    ):
        for wrong in (
            {"apply_url": url + "?next=https://example.com"},
            {"location_count": 2},
            {"locations": [None]},
            {"salary_min": "20000.01"},
            {"salary_period": "year"},
            {"salary_currency": "USD"},
            {"company": "另一主体"},
            {"closed_at": now.isoformat()},
            {"status": "expired"},
            {"posted_at": (now - timedelta(days=100)).isoformat()},
        ):
            assert partners.normalize(src, raw | wrong, now) is None
        assert sync(key) == 1 and sync(key) == 0
        assert read.call_count == 1 and not allowed(src, "track")
        row = Posting.objects.get(source=src)
        v = row.facts["variants"][0]
        assert v["salary"]["basis"] == "unknown" and v["mode"] == "unknown"
        assert row.valid_until == partners.UNTIL
        result = post(client, "searches", {"scope": "china", "text": "上海"}).json()[
            "matches"
        ][0]
        assert (
            result["source_url"] == "https://jobsweep.works/" and not result["license"]
        )
        assert client.get(result["entry"])["Location"] == url
        with patch.dict(partners.APPROVED, {key: set()}):
            assert client.get(result["entry"]).status_code == 404
        policy(key, "revoked")
        assert client.get(result["entry"]).status_code == 404


@pytest.mark.django_db
def test_pinned_files_fail_closed() -> None:
    from . import partners
    from .ingestion import sync
    from .models import SyncRun

    with (
        patch.object(partners, "UNTIL", timezone.now() + timedelta(hours=1)),
        patch.object(partners, "read", return_value=b"changed"),
    ):
        with pytest.raises(ValueError, match="snapshot changed"):
            sync("cleanfeeds-cn")
        assert not Posting.objects.exists()
        assert SyncRun.objects.get().state == "failed"
        assert sync("cleanfeeds-cn") == 0


@pytest.mark.django_db
def test_filing_is_scoped_to_checked_opening() -> None:
    from datetime import UTC, datetime

    from . import approvals
    from .management.commands.import_stapply import ingest
    from .partners import signature
    from .search import permitted_rows

    link = "https://arashivision.jobs.feishu.cn/social/position/123/detail"
    company = "影石创新科技股份有限公司"
    now = datetime(2026, 12, 24, 16, 42, tzinfo=UTC)
    item = sample() | {
        "company": company,
        "url": link,
        "title": "测试工程师",
        "location": "深圳",
        "posted_at": now.isoformat(),
        "fetched_at": now.isoformat(),
    }
    with (
        patch("django.utils.timezone.now", return_value=now),
        patch("jobs.stapply.datetime", wraps=datetime) as dt,
        patch(
            "jobs.management.commands.import_stapply.download",
            return_value=([item], {}),
        ),
        patch.object(
            approvals, "FILING_ROWS", {signature([link, item["title"], "CN-Shenzhen"])}
        ),
    ):
        dt.now.return_value = now
        assert ingest("feishu_hire", {}) == 1
        rows, _ = permitted_rows("china")
        profile = rows[0].facts.get("profile")
        assert profile and profile["trusted"] and profile["low"] == 2856
        Posting.objects.update(company="影石")
        assert not (permitted_rows("china")[0][0].facts.get("profile") or {}).get(
            "trusted"
        )


def test_ats_identity_stays_in_tenant() -> None:
    from .stapply import requisition

    a = "https://jobs.smartrecruiters.com/Alpha/744000123456789"
    assert requisition(a) == requisition(a + "--new-title")
    for other in [
        a + "0",
        a.replace("Alpha", "Beta"),
        a + "-job?next=x",
        a + "-job/extra",
        a.replace("smartrecruiters", "other"),
    ]:
        assert requisition(a) != requisition(other)


@pytest.mark.django_db
def test_eightfold_defaults_are_not_office_proof() -> None:
    from .management.commands.import_stapply import ingest
    from .search import permitted_rows

    link = "https://portal.careers.hsbc.com/careers/job/12345"
    raw = sample() | {
        "url": link,
        "workplace_type": "onsite",
        "description": "5 years of experience in financial services.",
    }
    with patch(
        "jobs.management.commands.import_stapply.download", return_value=([raw], {})
    ):
        assert ingest("eightfold", {}) == 1
    current = Posting.objects.get()
    assert current.facts["variants"][0]["mode"] == "unknown"
    assert not current.facts.get("experience")
    cached = current.facts
    cached["variants"][0]["mode"] = "onsite"
    Posting.objects.update(facts=cached)
    assert permitted_rows("china")[0][0].facts["variants"][0]["mode"] == "unknown"
