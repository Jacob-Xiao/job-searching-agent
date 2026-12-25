"""Opt-in synthetic M4 measurements. A random, isolated Django test database."""

import json
import os
import platform
import statistics
import time
import uuid
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path

import django
from django.db import connection, connections
from django.test import Client
from django.utils import timezone


def main() -> None:
    cli = ArgumentParser()
    cli.add_argument("--out", required=True, type=Path)
    cli.add_argument("--requests", type=int, default=500, choices=[10, 500])
    args = cli.parse_args()
    if args.out.exists():
        cli.error("choose new output")
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "jsa.settings")
    django.setup()
    from jobs.ingestion import demo_facts
    from jobs.models import Opportunity, Posting
    from jobs.sources import register

    original = connection.settings_dict["NAME"]
    name = "test_m4_" + uuid.uuid4().hex
    connection.settings_dict["TEST"]["NAME"] = name
    connection.creation.create_test_db(verbosity=0, autoclobber=False)
    try:
        assert connection.settings_dict["NAME"] == name
        src = register("demo-local")
        now = timezone.now()
        for page in range(50):
            opportunities = [Opportunity() for _ in range(1000)]
            Opportunity.objects.bulk_create(opportunities)
            Posting.objects.bulk_create(
                [
                    Posting(
                        source=src,
                        job=job,
                        external_id=str(page * 1000 + i),
                        title=f"Analyst Group{page * 1000 // 20 + i // 20:05}",
                        company="Sample",
                        city="CN-Hangzhou",
                        remote=False,
                        version=1,
                        checked_at=now,
                        valid_until=now + timedelta(days=1),
                        facts=demo_facts("hz-01", "CN-Hangzhou"),
                    )
                    for i, job in enumerate(opportunities)
                ]
            )
        with connection.cursor() as cur:
            cur.execute("ANALYZE jobs_posting")

        def worker(i: int) -> list[float]:
            client = Client(HTTP_HOST="localhost")
            times = []
            try:
                for j in range(1 + args.requests // 10):
                    start = time.perf_counter()
                    resp = client.post(
                        "/api/v1/searches",
                        {"spec": {"must": {"role_any": [f"Group{i + j * 10:05}"]}}},
                        content_type="application/json",
                    )
                    elapsed = time.perf_counter() - start
                    assert resp.status_code == 200 and resp.json()["total"] == 20, (
                        resp.status_code
                    )
                    if j:
                        times.append(elapsed)
            finally:
                connections.close_all()
            return times

        with ThreadPoolExecutor(max_workers=10) as pool:
            values = sorted(x for row in pool.map(worker, range(10)) for x in row)
        report = {
            "at": now.isoformat(),
            "platform": platform.platform(),
            "cpu": platform.processor(),
            "logical_processors": os.cpu_count(),
            "pg": getattr(connection, "pg_version", None),
            "rows": 50000,
            "concurrency": 10,
            "requests": len(values),
            "warmup": 10,
            "condition": "role_any 20/50000, synthetic local POST through Django test client",
            "median_s": round(statistics.median(values), 4),
            "p95_s": round(values[(95 * len(values) + 99) // 100 - 1], 4),
            "max_s": round(max(values), 4),
        }
        with args.out.open("x", encoding="utf-8") as out:
            json.dump(report, out, indent=2)
            out.write("\n")
        print(report)
    finally:
        if connection.settings_dict["NAME"] == name:
            connection.creation.destroy_test_db(original, verbosity=0)


if __name__ == "__main__":
    main()
