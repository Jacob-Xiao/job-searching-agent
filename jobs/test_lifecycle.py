import pytest
from django.test import Client
from django.utils import timezone

from .ingestion import samples
from .models import Posting, Source
from .sources import policy, register
from .test_m1 import post

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("sample_catalog")]


def test_t10() -> None:
    from .lifecycle import Page, apply_page, begin, fail

    src = register("demo-local")
    rows = samples(src)

    def full(serial: str, n: int) -> None:
        run = begin(src, "all", True)
        apply_page(run, Page(rows[:n], snapshot=serial))

    full("v1", 4)
    victim = Posting.objects.get(external_id="bj-04")
    for exc in (TimeoutError(), ValueError("429")):
        run = begin(src, "all", True)
        apply_page(run, Page(rows[:2], cursor="p2"))
        fail(run, exc)
        victim.refresh_from_db()
        assert victim.misses == 0 and victim.status == "open"
    run = begin(src, "all", True)
    apply_page(run, Page(rows[:2], cursor="p2"))
    with pytest.raises(ValueError):
        apply_page(run, Page(rows[2:], cursor="p2"))
    with pytest.raises(ValueError):
        apply_page(run, Page([], snapshot="incomplete"))
    fail(run, ValueError("loop"))
    for subset in ([], rows[:1]):
        run = begin(src, "all", True)
        with pytest.raises(ValueError):
            apply_page(run, Page(subset, snapshot="bad"))
        fail(run, ValueError("drop"))
    full("v2", 3)
    full("v2", 3)
    victim.refresh_from_db()
    assert victim.status == "open" and victim.misses == 1
    run = begin(src, "all", True)
    apply_page(run, Page([], unchanged=True, snapshot="v2"))
    full("v3", 3)
    victim.refresh_from_db()
    assert victim.status == "closed"
    full("v1", 4)
    victim.refresh_from_db()
    assert victim.status == "closed"
    full("v4", 4)
    full("v5", 4)
    victim.refresh_from_db()
    assert victim.job is not None
    assert victim.job.batch == 2 and Posting.objects.count() == 4


def test_t09_t11(client: Client) -> None:
    from .lifecycle import Page, apply_page, begin, signal, split

    a = register("demo-local")
    b = register("demo-remote")
    sample = samples(a)[0]
    sample.facts = {"entity": "test", "requisition": "007", "department": "A"}

    def send(src: Source, department: str = "A") -> Posting:
        row = samples(src)[0]
        row.title = sample.title
        row.company = sample.company
        row.facts = sample.facts | {"department": department}
        apply_page(begin(src, "all", True), Page([row], snapshot=str(timezone.now())))
        return Posting.objects.get(source=src)

    left = send(a)
    right = send(b)
    assert left.job_id == right.job_id
    data = post(client, "searches", {"text": "数据分析师"}).json()
    assert len(data["matches"]) == 1 and len(data["matches"][0]["entries"]) == 2
    right = send(b, "B")
    assert right.job_id != left.job_id
    right = send(b)
    signal(left, "closed")
    assert right.job is not None
    assert not right.job.closed
    left = send(a)
    assert left.job is not None and left.job.batch == 1
    split(right)
    assert send(b).job_id != left.job_id
    assert len(post(client, "searches", {"text": "数据分析师"}).json()["matches"]) == 2
    for why in ("404", "unlisted", "410", "expired"):
        signal(left, why)
        assert (
            len(post(client, "searches", {"text": "数据分析师"}).json()["matches"]) == 1
        )
        assert left.job is not None
        batch = left.job.batch
        left = send(a)
        assert left.job is not None
        assert left.job.batch == batch + (why != "404")
    policy(a.key, "revoked")
    assert Posting.objects.count() == 1


def test_resume_and_fencing() -> None:
    from .lifecycle import Page, apply_page, begin, fail
    from .models import Checkpoint

    src = register("demo-local")
    rows = samples(src)
    first = begin(src, "all", True)
    apply_page(first, Page(rows[:2], cursor="next"))
    with pytest.raises(ValueError):
        begin(src, "all", True)
    fail(first, TimeoutError())
    second = begin(src, "all", True, resume=True)
    assert first.pk == second.pk and second.pages == 1 and second.cursors == ["next"]
    with pytest.raises(PermissionError):
        apply_page(first, Page(rows[2:], snapshot="v1"))
    apply_page(second, Page(rows[2:], snapshot="v1"))
    assert second.complete and second.count == 4
    old = begin(src, "all", True)
    Checkpoint.objects.update(lease_until=timezone.now())
    new = begin(src, "all", True)
    with pytest.raises(PermissionError):
        apply_page(old, Page(rows, snapshot="stale"))
    fail(old, PermissionError())
    with pytest.raises(ValueError):
        apply_page(new, Page([], unchanged=True, snapshot="stale"))
    apply_page(new, Page([], unchanged=True, snapshot="v1"))
    assert Checkpoint.objects.get().latest_id == second.pk


def test_stale_slice() -> None:
    from .lifecycle import Page, apply_page, begin, signal

    src = register("demo-local")
    old = begin(src, "slice1", False)
    latest = begin(src, "slice2", False)
    apply_page(latest, Page(samples(src)))
    item = Posting.objects.first()
    assert item is not None
    signal(item, "410")
    with pytest.raises(ValueError):
        apply_page(old, Page(samples(src)))
    item.refresh_from_db()
    assert item.status == "closed"


def test_staff_actions(client: Client) -> None:
    from django.contrib.auth.models import User

    from .ingestion import sync
    from .models import MergeLog

    sync("demo-local")
    staff = User.objects.create_superuser("review", password=None)
    client.force_login(staff)
    obj = Posting.objects.get(external_id="bj-04")
    for model, pk, action in [
        ("source", "demo-local", "pause"),
        ("source", "demo-local", "resume"),
        ("posting", str(obj.pk), "detach"),
    ]:
        path = f"/admin/jobs/{model}/"
        assert client.get(f"{path}{pk}/change/").status_code == 200
        assert (
            client.post(path, {"action": action, "_selected_action": pk}).status_code
            == 302
        )
        if model == "source":
            assert Source.objects.get().paused == (action == "pause")
    obj.refresh_from_db()
    assert obj.separate and MergeLog.objects.filter(reason="manual split").exists()


def test_single_posting_review() -> None:
    from unittest.mock import patch

    from django.core.management import call_command
    from django.core.management.base import CommandError

    from .ingestion import sync
    from .test_policies import mock_row

    with patch("jobs.himalayas.page", return_value=([mock_row()], {})):
        sync("himalayas")
    obj = Posting.objects.get()
    for code, status in [(429, "open"), (404, "quarantine"), (410, "closed")]:
        with patch("jobs.himalayas.request", side_effect=ValueError(f"HTTP {code}")):
            if code == 429:
                with pytest.raises(CommandError):
                    call_command("check_posting", str(obj.pk))
            else:
                call_command("check_posting", str(obj.pk))
        obj.refresh_from_db()
        assert obj.status == status
    policy("himalayas", "pause")
    with patch("jobs.himalayas.request") as fetch:
        with pytest.raises(CommandError):
            call_command("check_posting", str(obj.pk))
        fetch.assert_not_called()


def test_replay_remote_cache_headers() -> None:
    """The recorded response cannot extend a posting's lifetime on replay."""
    import json
    from email.utils import parsedate_to_datetime
    from pathlib import Path
    from unittest.mock import patch

    from .ingestion import sync
    from .test_policies import mock_row

    archive = Path(__file__).resolve().parents[1] / "m0" / "remote_m2.json"
    first, second = json.loads(archive.read_text(encoding="utf-8"))["pages"]

    # Replay each archived Age at receipt, independently of today's wall clock.
    with (
        patch("jobs.himalayas.datetime") as clock,
        patch("jobs.himalayas.page", return_value=([mock_row()], second)),
    ):
        clock.now.return_value = parsedate_to_datetime(second["date"])
        sync("himalayas")
    row = Posting.objects.get()
    assert (row.valid_until - row.checked_at).total_seconds() == 612
    with (
        patch("jobs.himalayas.datetime") as clock,
        patch("jobs.himalayas.page", return_value=([mock_row()], first)),
        patch("jobs.himalayas.request", side_effect=TimeoutError),
        pytest.raises(ValueError, match="stale response"),
    ):
        clock.now.return_value = parsedate_to_datetime(first["date"])
        sync("himalayas")
    assert Posting.objects.get().valid_until == row.valid_until
