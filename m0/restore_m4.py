"""Local synthetic PostgreSQL recovery drill, never dump or overwrite the pilot."""

import json
import os
import subprocess
import tempfile
import uuid
from argparse import ArgumentParser
from pathlib import Path

import django
from django.conf import settings
from django.db import connection
from django.test import Client, override_settings
from django.utils import timezone


def main() -> None:
    cli = ArgumentParser()
    cli.add_argument("--out", required=True, type=Path)
    args = cli.parse_args()
    if args.out.exists():
        cli.error("choose a new report")
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "jsa.settings")
    django.setup()
    from django.contrib.auth.models import User
    from django.contrib.sessions.models import Session

    from jobs.ingestion import sync
    from jobs.models import Marker, Posting, SavedSearch, Source
    from jobs.retention import replay
    from jobs.sources import policy

    config = connection.settings_dict
    original = config["NAME"]
    if config["HOST"] not in {"127.0.0.1", "localhost"}:
        raise ValueError("local exercise only")
    name = "test_m4_drill_" + uuid.uuid4().hex
    config["TEST"]["NAME"] = name
    connection.creation.create_test_db(verbosity=0, autoclobber=False)
    try:
        if config["NAME"] != name:
            raise ValueError("not the isolated database")
        with (
            tempfile.TemporaryDirectory(dir=settings.BASE_DIR / ".local") as folder,
            override_settings(JSA_LEDGER=Path(folder) / "log.db"),
        ):
            sync("demo-local")
            sync("demo-remote")
            c = Client(HTTP_HOST="localhost")
            c.force_login(User.objects.create_user("demo"))
            result = c.post(
                "/api/v1/searches", {"text": "杭州"}, content_type="application/json"
            ).json()
            saved = c.post(
                "/api/v1/saved-searches",
                {"search": result["id"], "revision": 1},
                content_type="application/json",
            ).json()
            ref = {"search": result["id"], "job": result["matches"][0]["id"]}
            favorite = c.post(
                "/api/v1/favorites", ref, content_type="application/json"
            ).json()
            feedback = c.post(
                "/api/v1/feedback",
                ref | {"kind": "expired"},
                content_type="application/json",
            ).json()
            backup = Path(folder) / "synthetic.dump"
            flags = [
                "-h",
                config["HOST"],
                "-p",
                str(config["PORT"]),
                "-U",
                config["USER"],
                "-w",
                "-d",
                name,
            ]
            env = dict(os.environ, PGPASSWORD=config["PASSWORD"])
            subprocess.run(
                [
                    "pg_dump",
                    *flags,
                    "-Fc",
                    "--exclude-table-data=django_session",
                    "-f",
                    str(backup),
                ],
                env=env,
                check=True,
            )
            if (
                c.delete("/api/v1/saved-searches/" + saved["id"]).status_code != 204
                or c.delete("/api/v1/feedback/" + feedback["id"]).status_code != 204
            ):
                raise ValueError("deletion failed")
            policy("demo-remote", "revoked")
            connection.close()
            # The only restore target is the freshly created private fixture DB.
            subprocess.run(
                [
                    "pg_restore",
                    *flags,
                    "--single-transaction",
                    "--clean",
                    "--if-exists",
                    "--no-owner",
                    str(backup),
                ],
                env=env,
                check=True,
            )
            assert SavedSearch.objects.count() == 1 and Marker.objects.count() == 2
            assert Posting.objects.filter(source_id="demo-remote").count() == 2
            replay()
            replay()
            assert not Session.objects.exists()
            assert (
                Marker.objects.count() == 1
                and Marker.objects.filter(pk=favorite["id"], kind="favorite").exists()
            )
            assert (
                not SavedSearch.objects.exists()
                and not Posting.objects.filter(source_id="demo-remote").exists()
            )
            assert Source.objects.get(pk="demo-remote").mode == "revoked"
            report = {
                "at": timezone.now().isoformat(),
                "synthetic": True,
                "dump_bytes": backup.stat().st_size,
                "restored_before_replay": {
                    "saved": 1,
                    "feedback": 1,
                    "independent_favorite": 1,
                    "revoked_source_rows": 2,
                },
                "after_replay_twice": {
                    "saved": 0,
                    "feedback": 0,
                    "independent_favorite": 1,
                    "revoked_source_rows": 0,
                    "sessions": 0,
                },
            }
    finally:
        if config["NAME"] == name:
            connection.creation.destroy_test_db(original, verbosity=0)
    with args.out.open("x", encoding="utf8") as out:
        json.dump(report, out, indent=2)
        out.write("\n")
    print(report)


if __name__ == "__main__":
    main()
