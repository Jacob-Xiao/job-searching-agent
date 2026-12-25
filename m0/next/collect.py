"""Build a transient five-city projection from each complete Apache-2.0 active release."""

import hashlib
import io
import json
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from importlib import import_module
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.request import urlopen

from jobs.disclosures import extract

REPO = "scholarweave/Jobs-Dataset-v2"
REVS = (
    "a41e64cc21721c31e07eca0f99ec29159d3f4238",
    "0243ec7ce98b067a149ae9270e5bc74768803e5a",
)
BASE = "https://huggingface.co/datasets/" + REPO + "/resolve/"
DIR = Path(".local/m5-ojd-full")
COMPANIES = "data/companies/snapshot_date=2026-09-26/part-00000.parquet"
CITIES = {
    "Shanghai",
    "Beijing",
    "Hangzhou",
    "Guangzhou",
    "Shenzhen",
    "上海",
    "杭州",
    "北京",
    "深圳",
    "广州",
}


def get(rev: str, path: str, limit: int, sha: str = "") -> bytes:
    for attempt in range(3):
        try:
            with urlopen(BASE + rev + "/" + path, timeout=65) as resp:
                b = resp.read(limit + 1)
            if len(b) > limit or sha and hashlib.sha256(b).hexdigest() != sha:
                raise ValueError("size or digest")
            return b
        except HTTPError as err:
            if err.code < 500:
                raise ValueError(f"status {err.code}") from None
        except OSError:
            pass
        time.sleep(2**attempt)
    raise ValueError("transfer failed")


def stage(rev: str) -> None:
    pq = import_module("pyarrow.parquet")
    folder = DIR / rev
    folder.mkdir(exist_ok=True, parents=True)
    info = get(rev, "data/manifests/current.json", 250000)
    m = json.loads(info)
    shards = m["active"]["full"]["shards"]
    if set(shards) != {str(n) for n in range(64)} or m["companies"] != [COMPANIES]:
        raise ValueError("layout")
    co = get(
        rev,
        COMPANIES,
        17000000,
        "0cb8de6edb2a749183013df7f3408373e8d0a4bf13af0a0c9e13563ccd693e65",
    )
    companies = {
        r["id"]: r["name"]
        for r in pq.read_table(io.BytesIO(co), columns=["id", "name"]).to_pylist()
    }

    def read(n: int) -> dict[str, Any]:
        path = f"data/active/full/current/shard_{n:04d}.parquet"
        meta = shards[str(n)]
        if meta["path"] != path or not 0 < meta["bytes"] < 140000000:
            raise ValueError("untrusted shard")
        local = folder / f"{n}.json"
        if local.exists():
            record = json.loads(local.read_text(encoding="utf-8"))
            if record["hash"] == meta["sha256"]:
                return dict(record)
        raw = get(rev, path, meta["bytes"], meta["sha256"])
        file = pq.ParquetFile(io.BytesIO(raw))
        ids = []
        cn = []
        for batch in file.iter_batches(
            batch_size=512,
            columns=[
                "id",
                "job_id",
                "company_id",
                "country",
                "title",
                "workplace_type",
                "is_remote",
                "apply_url",
                "employment_type",
                "posted_at",
                "last_seen_at",
                "job_model_json",
            ],
        ):
            ids.extend(batch.column("id").to_pylist())
            indices = [
                i
                for i, x in enumerate(batch.column("country").to_pylist())
                if x in ("CN", "China", "中国")
            ]
            if not indices:
                continue
            for row in batch.take(indices).to_pylist():
                model = json.loads(row["job_model_json"] or "{}")
                if isinstance(model, str) and model.startswith("{"):
                    model = json.loads(model)
                if not isinstance(model, dict) or not isinstance(
                    model.get("location"), dict
                ):
                    continue
                loc = model["location"]
                city = str(loc.get("city") or "").strip().removesuffix("市").title()
                if city not in CITIES or loc.get("country") not in (
                    "China",
                    "CN",
                    "中国",
                ):
                    continue
                company = companies.get(row["company_id"])
                if not company or not row["title"] or "@" in company + row["title"]:
                    continue
                salary = model.get("compensation") or {}
                if not isinstance(salary, dict):
                    salary = {}
                row.update(
                    location_city=city,
                    location_country_code="CN",
                    posting_id=str(row["id"]),
                    salary_min=salary.get("min_amount", salary.get("min")),
                    salary_max=salary.get("max_amount", salary.get("max")),
                    salary_currency=salary.get("currency"),
                    salary_frequency=salary.get("interval", salary.get("period")),
                )
                text = (
                    model.get("description_plain")
                    or model.get("description_text")
                    or ""
                )
                ev = extract({"description": text})
                cn.append(
                    {
                        k: row[k]
                        for k in (
                            "posting_id",
                            "title",
                            "apply_url",
                            "country",
                            "location_city",
                            "location_country_code",
                            "workplace_type",
                            "is_remote",
                            "employment_type",
                            "posted_at",
                            "last_seen_at",
                            "salary_min",
                            "salary_max",
                            "salary_currency",
                            "salary_frequency",
                        )
                    }
                    | {
                        "company": company,
                        "deadline": model.get("expires_at"),
                        "loc_remote": loc.get("is_remote"),
                        "salary_fields": sorted(salary),
                        "experience": ev["experience"],
                        "described_mode": ev["mode"],
                        "described_pay": ev["salary"],
                    }
                )
        if (
            len(ids) != file.metadata.num_rows
            or not all(ids)
            or len(set(ids)) != len(ids)
        ):
            raise ValueError("unexpected IDs")
        rec = {"hash": meta["sha256"], "rows": len(ids), "facts": cn}
        local.write_text(
            json.dumps(rec, default=str, ensure_ascii=False), encoding="utf-8"
        )
        return rec

    started = datetime.now(UTC).isoformat()
    with ThreadPoolExecutor(max_workers=3) as pool:
        items = []
        for i, result in enumerate(pool.map(read, range(64))):
            items.append(result)
            if i % 8 == 7:
                print(rev[:7], i + 1, flush=True)
    total = sum(x["rows"] for x in items)
    if total != m["totals"]["active_jobs"]:
        raise ValueError(f"row count {total} vs {m['totals']['active_jobs']}")
    facts = [r for x in items for r in x["facts"]]
    if len({r["posting_id"] for r in facts}) != len(facts):
        raise ValueError("repeated ID in projection")
    report = {
        "rev": rev,
        "at": m["active"]["as_of"],
        "complete_rows": total,
        "shards": 64,
        "bytes": sum(x["bytes"] for x in shards.values()),
        "manifest": hashlib.sha256(info).hexdigest(),
        "companies": len(companies),
        "cn": len(facts),
    }
    payload = json.dumps(
        {"version": report, "facts": facts},
        ensure_ascii=False,
        sort_keys=True,
        default=str,
    ).encode()
    (folder / "projection.json").write_bytes(payload)
    report.update(
        digest=hashlib.sha256(payload).hexdigest(),
        started=started,
        finished=datetime.now(UTC).isoformat(),
    )
    print(json.dumps(report), flush=True)
    print(
        Counter(
            x["apply_url"].split("/")[2]
            for x in facts
            if x["apply_url"] and x["apply_url"].startswith("https://")
        ).most_common(10),
        Counter(x["workplace_type"] for x in facts),
        Counter(x["salary_currency"] for x in facts),
        flush=True,
    )


if __name__ == "__main__":
    for revision in REVS:
        stage(revision)
