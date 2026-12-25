"""Local deletion log outside the restored Postgres database. No query text."""

import sqlite3
from contextlib import closing
from pathlib import Path

from django.conf import settings
from django.contrib.sessions.models import Session
from django.db import connection, transaction

from .models import Marker, SavedSearch, SearchSession, Source, WebFavorite


def path() -> Path:
    override = getattr(settings, "JSA_LEDGER", None)
    name = str(connection.settings_dict["NAME"])
    return (
        Path(override)
        if override
        else settings.BASE_DIR
        / ".local"
        / (
            "test-deletions.sqlite3"
            if name.startswith("test_")
            else "deletions.sqlite3"
        )
    )


def record(kind: str, key: str, version: int = 0) -> None:
    record_many([(kind, key, version)])


def record_many(rows: list[tuple[str, str, int]]) -> None:
    # Write ahead. A failed ledger write prevents a successful deletion response.
    file = path()
    file.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(file)) as db, db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS removals (kind TEXT, key TEXT, version INTEGER, PRIMARY KEY(kind,key,version))"
        )
        db.executemany("INSERT OR IGNORE INTO removals VALUES (?,?,?)", rows)


@transaction.atomic
def replay() -> None:
    from .sources import CATALOG, policy, prune, register

    with closing(
        sqlite3.connect(path().resolve(strict=True).as_uri() + "?mode=ro", uri=True)
    ) as db:
        if db.execute("PRAGMA integrity_check").fetchone() != ("ok",):
            raise ValueError("invalid deletion history")
        rows = db.execute("SELECT kind,key,version FROM removals").fetchall()
    for kind, key, version in rows:
        if kind == "source":
            if key in CATALOG:
                register(key)
            if Source.objects.filter(pk=key, policy_version__lte=version).exists():
                policy(key, "revoked")
                Source.objects.filter(pk=key).update(policy_version=version + 1)
        elif kind == "marker":
            Marker.objects.filter(pk=key).delete()
        elif kind == "web_favorite":
            WebFavorite.objects.filter(pk=key).delete()
        elif kind == "claimed_session":
            # Never expose a pre-login guest copy after restoring an older backup.
            SearchSession.objects.filter(pk=key, owner=None).delete()
        elif kind == "session":
            SearchSession.objects.filter(pk=key).delete()
        elif kind == "saved":
            SavedSearch.objects.filter(pk=key, revision__lte=version).delete()
        else:
            raise ValueError("unknown tombstone")
    Session.objects.all().delete()
    prune()
