from datetime import timedelta
from unittest.mock import patch

import pytest
from django.utils import timezone

from .ingestion import fetch, sync
from .models import Posting
from .sources import CATALOG, LIVE, register
from .stapply import requisition
from .test_policies import mock_row

pytestmark = pytest.mark.django_db


def test_stale_index_is_discovery_only() -> None:
    old = mock_row()
    item = old | {"title": "Updated opening"}
    with (
        patch("jobs.himalayas.page", return_value=([old], {"age": "12401"})),
        patch(
            "jobs.himalayas.request", return_value=({"job": item}, {"age": "298"})
        ) as refresh,
    ):
        rows = fetch(register(LIVE))
    assert len(rows) == 1 and rows[0].title == item["title"]
    assert rows[0].valid_until - rows[0].checked_at == timedelta(seconds=602)
    assert "description" not in rows[0].facts
    refresh.assert_called_once_with("/jobs/api/companies/example/jobs/sales")


def test_smartrecruiters_canonical_tenant() -> None:
    url = "https://jobs.smartrecruiters.com/DemoCompany/744000012345678"
    assert requisition(url) == requisition(
        url.replace("DemoCompany", "democompany") + "-job"
    )
    assert requisition(url) != requisition(url.replace("DemoCompany", "Other"))
    assert requisition(url) != requisition(url.replace("678", "679"))


def test_mainland_snapshot_in_catalog() -> None:
    assert "openjobdata-cn" in CATALOG


@pytest.mark.parametrize(
    "fault", ["stale", "identity", "country", "missing", "error", "limit"]
)
def test_detail_cannot_resurrect_old_list(fault: str) -> None:
    from .himalayas import JobStatus

    original = mock_row()
    fresh = original.copy()
    if fault == "identity":
        fresh["guid"] += "-different"
    if fault == "country":
        fresh["locationRestrictions"] = ["US"]
    if fault == "missing":
        fresh.pop("title")
    with (
        patch("jobs.himalayas.page", return_value=([original], {"age": "3600"})),
        patch(
            "jobs.himalayas.request",
            return_value=(
                {"job": fresh},
                {"age": "900" if fault == "stale" else "123"},
            ),
            side_effect={"error": TimeoutError(), "limit": JobStatus(429)}.get(fault),
        ),
        pytest.raises(ValueError),
    ):
        sync(LIVE)
    assert not Posting.objects.exists()


@pytest.mark.parametrize("state", [{"isClosed": True}, {"isListed": False}])
def test_closed_detail_is_not_a_fresh_posting(state: dict[str, bool]) -> None:
    original = mock_row()
    with (
        patch("jobs.himalayas.page", return_value=([original], {"age": "7200"})),
        patch(
            "jobs.himalayas.request",
            return_value=({"job": original | state}, {"age": "0"}),
        ),
        pytest.raises(ValueError),
    ):
        sync(LIVE)
    assert not Posting.objects.exists()


def test_explicit_job_removal() -> None:
    from .himalayas import JobStatus

    row = mock_row()
    with patch("jobs.himalayas.page", return_value=([row], {"age": "0"})):
        sync(LIVE)
    with (
        patch("jobs.himalayas.page", return_value=([row], {"age": "7200"})),
        patch("jobs.himalayas.request", side_effect=JobStatus(410)),
        pytest.raises(ValueError),
    ):
        sync(LIVE)
    assert Posting.objects.get().status == "closed"


@pytest.mark.parametrize(
    ("url", "status"),
    [
        ("https://jobs.smartrecruiters.com/Example/744000123456789", "quarantine"),
        ("https://job-boards.greenhouse.io/lunarenergy/jobs/6266894004", "quarantine"),
        ("https://job-boards.greenhouse.io/example/jobs/123456789", "open"),
    ],
)
def test_whole_releases_order_and_replay(
    monkeypatch: pytest.MonkeyPatch, url: str, status: str
) -> None:
    import hashlib

    from . import openjobdata as o
    from .lifecycle import Page, apply_page, begin, fail
    from .management.commands.import_openjobdata import ingest
    from .models import Checkpoint

    src = register(o.KEY)
    now = timezone.now()
    monkeypatch.setattr("jobs.approvals.UNTIL", now + timedelta(hours=5))
    row = {
        "title": "Sales",
        "country": "China",
        "location_city": "Shanghai",
        "location_country_code": "CN",
        "company": "Example",
        "apply_url": url,
        "is_remote": False,
        "loc_remote": False,
        "workplace_type": "onsite",
        "employment_type": "FullTime",
        "posted_at": now.isoformat(),
        "last_seen_at": now.isoformat(),
        "deadline": None,
    }
    a, b = list(o.EDITIONS)
    items = [o.project(src, row, v, now) for v in (a, b)]
    first, last = items
    assert first and last and first.facts["variants"][0]["mode"] == "unknown"
    assert o.project(src, row | {"location_city": "Hong Kong"}, a, now) is None
    assert o.project(src, row | {"is_remote": True}, a, now) is None
    assert (
        o.project(
            src, row | {"apply_url": str(row["apply_url"]) + "?redirect=x"}, a, now
        )
        is None
    )
    for bad in (
        Page([last], snapshot=b),
        Page([first], snapshot=a),
        Page([first], cursor="1"),
    ):
        run = begin(src, o.SCOPE, True)
        with pytest.raises(ValueError):
            apply_page(run, bad)
        fail(run, ValueError())
    assert not Posting.objects.exists() and not Checkpoint.objects.get().latest_id
    ids = hashlib.sha256(first.external_id.encode()).hexdigest()
    with (
        patch.dict(o.MEMBERS, {a: ids, b: ids}),
        patch(
            "jobs.management.commands.import_openjobdata.read_edition",
            side_effect=[([first], {}), ([last], {})],
        ),
    ):
        assert ingest() == [1, 1]
        assert Posting.objects.get().status == status
        assert not ingest() and Posting.objects.get().status == status
    cp = Checkpoint.objects.get()
    assert (
        cp.latest
        and cp.latest.complete
        and cp.latest.snapshot == b
        and Posting.objects.count() == 1
    )
    with pytest.raises(ValueError):
        apply_page(begin(src, o.SCOPE, True), Page([first], snapshot=a))


def test_cross_feed_entity_is_not_a_department_alias() -> None:
    from .management.commands.import_stapply import ingest
    from .test_stapply import sample
    from .yubhub import RIGHTS, normalize

    link = "https://portal.careers.hsbc.com/careers/job/98765"
    entry = sample() | {
        "company": "HSBC",
        "url": link,
        "location": "Shanghai, China",
        "title": "Portfolio Manager",
    }
    with patch(
        "jobs.management.commands.import_stapply.download", return_value=([entry], {})
    ):
        assert ingest("eightfold", {}) == 1
    original = Posting.objects.get()
    other = register("yubhub-shanghai")
    item = {
        "identifier": {"value": "job_abcdefg"},
        "hiringOrganization": {"name": "GCIO"},
        "title": entry["title"],
        "url": link,
        "x-apply-url": link,
        "jobLocation": {
            "address": {"addressCountry": "CN", "addressLocality": "Shanghai"}
        },
    }
    feed = {
        "x-rights": RIGHTS,
        "x-facet": {"type": "city", "slug": "shanghai", "count": 1},
        "jobs": [item],
    }
    alternate = normalize(other, feed)[0]
    assert (
        alternate.facts["entity"] == original.facts["entity"]
        and alternate.company == "GCIO"
    )
    item["title"] = "Different Role"
    assert normalize(other, feed)[0].facts["entity"] != original.facts["entity"]
