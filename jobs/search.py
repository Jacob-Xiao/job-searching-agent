"""Session-scoped query handles. Local results always follow current policy."""

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from django.core import signing
from django.core.cache import cache
from django.db import connection
from django.db.models import BooleanField, Count, Max
from django.db.models.expressions import RawSQL
from django.http import Http404, HttpRequest
from django.utils import timezone
from django.utils.crypto import salted_hmac

from . import history, openjobdata, supplement, web_jobs
from .contracts import CITIES, SearchSpec, public_spec
from .deepseek import private_text
from .facts import Facts, format_pay
from .himalayas import valid_pair
from .ingestion import samples
from .matching import FAIL, UNKNOWN, Verdict, evaluate
from .matching import size as assess_size
from .models import AgentTask, Marker, Posting, Source
from .partners import PARTNERS, SWEEP, attach_filing, reviewed
from .ranking import VERSION, rank, sort_key
from .recall import recall
from .revisions import edit
from .sources import CATALOG, DEMO, LIVE, allowed, prune
from .stapply import FILES, admitted
from .yubhub import CREDIT, FEEDS, safe_apply

TTL = 900
# HTML history and web results survive eviction of this page cache.
PAGE_TTL = 1800
MODES = {
    "remote": "全远程",
    "onsite": "现场办公",
    "hybrid": "混合办公",
    "unknown": "办公方式待确认",
}
EXPERIENCE = {
    "general": "通用经验",
    "role_specific": "岗位专项经验（详见原站）",
    "development": "开发经验",
    "architecture": "架构经验",
}
LOCATIONS = {code: name for name, code in CITIES.items()}


def owner(request: HttpRequest) -> str:
    if "scope_id" not in request.session:
        request.session["scope_id"] = uuid.uuid4().hex
    return f"{request.user.pk}:{request.session['scope_id']}"


class Conflict(ValueError):
    pass


@dataclass
class Snapshot:
    scope: str
    spec: SearchSpec | None
    revision: int = 1
    history: list[SearchSpec | None] = field(default_factory=list)
    stamp: str = field(default_factory=lambda: uuid.uuid4().hex)
    at: datetime = field(default_factory=timezone.now)
    db_snapshot: str = ""
    populations: dict[str, tuple[int, int, int]] = field(default_factory=dict)
    fingerprints: set[str] = field(default_factory=set)
    order: list[tuple[str, str]] = field(default_factory=list)
    progress: str = "disabled"
    web: dict[str, Any] | None = None
    persistent: bool = False
    expired_web: bool = False
    web_at: datetime | None = None
    refresh_failed: bool = False

    def fetch_web(self, spec: SearchSpec) -> None:
        self.web = web_jobs.search(spec)
        if self.web["status"] in ("ready", "empty"):
            self.web_at = self.at


def token(request: HttpRequest, handle: uuid.UUID) -> str:
    return f"search:{owner(request)}:{handle}"


def snapshot(request: HttpRequest, handle: uuid.UUID) -> Snapshot:
    key = token(request, handle)
    state = cache.get(key)
    if isinstance(state, Snapshot) and not state.persistent:
        return state
    # Check ownership and the latest version even on cache hits. Another browser
    # may have edited or deleted the same account's session.
    sessions = history.owned(request).filter(pk=handle)
    if isinstance(state, Snapshot) and sessions.filter(stamp=state.stamp).exists():
        return state
    saved = sessions.first()
    if saved is None:
        raise Http404
    state = Snapshot(
        scope=saved.scope,
        spec=SearchSpec.model_validate(saved.spec) if saved.spec else None,
        revision=saved.revision,
        history=[SearchSpec.model_validate(q) if q else None for q in saved.undo],
        stamp=saved.stamp,
        persistent=True,
        web=saved.web_snapshot,
        web_at=saved.web_at,
        expired_web=saved.online and saved.web_snapshot is None,
    )
    # Recheck current source permissions and expiry; never call a provider on GET.
    freeze(state)
    cache.set(key, state, timeout=PAGE_TTL)
    return state


def fingerprint(row: Posting) -> str:
    return reference(
        row.pk,
        row.version,
        row.content_hash,
        row.job_id,
        row.status,
        row.job.batch if row.job else 1,
    )


def reference(
    pk: uuid.UUID,
    version: int,
    content: str,
    job: uuid.UUID | None,
    status: str,
    batch: int | None,
) -> str:
    return salted_hmac(
        "m3", f"{pk}:{version}:{content}:{job}:{status}:{batch or 1}"
    ).hexdigest()


def lookup(request: HttpRequest, handle: uuid.UUID) -> tuple[str, SearchSpec | None]:
    s = snapshot(request, handle)
    return s.scope, s.spec


def create(
    request: HttpRequest,
    scope: str,
    spec: SearchSpec | None,
    *,
    online: bool = False,
    remember: bool = False,
) -> uuid.UUID:
    if scope == "demo" and not all(k in CATALOG for k in DEMO):
        raise Http404
    handle = uuid.uuid4()
    if spec and spec.revision != 1:
        raise ValueError("use a revision operation")
    state = Snapshot(scope, spec)
    if online and scope == "china" and spec:
        state.fetch_web(spec)
    freeze(state)
    if remember and spec:
        state.persistent = True
        history.remember(request, handle, state)
    cache.set(
        token(request, handle), state, timeout=PAGE_TTL if state.persistent else TTL
    )
    return handle


def match(job: Posting, spec: SearchSpec | None) -> str:
    return evaluate(job, spec).state


def permitted_rows(
    scope: str,
    spec: SearchSpec | None = None,
    universe: set[str] | None = None,
    populations: dict[str, tuple[int, int, int]] | None = None,
    as_of: str = "",
) -> tuple[list[Posting], list[dict[str, Any]]]:
    prune()
    results = []
    states = []
    for src in Source.objects.filter(
        pk__in=[*FEEDS, *FILES, *PARTNERS]
        if scope == "china"
        else [LIVE]
        if scope == "live"
        else DEMO
    ).order_by("key"):
        if not allowed(src, "read"):
            continue
        total = None
        if allowed(src, "temporary"):
            rows = samples(src)
        else:
            query = Posting.objects.filter(
                source=src,
                version=src.policy_version,
                valid_until__gt=timezone.now(),
                status="open",
            )
            if populations is not None:
                summary = query.aggregate(
                    total=Count("job_id", distinct=True), run=Max("observed_id")
                )
                total = summary["total"]
                populations[src.key] = (src.policy_version, total, summary["run"] or 0)
                if as_of:
                    # A relaxation can inspect non-candidates, but only if their
                    # current row and opening were visible at the initial read.
                    query = query.filter(
                        RawSQL(
                            "pg_visible_in_snapshot(jobs_posting.xmin::text::xid8,%s::pg_snapshot) AND pg_visible_in_snapshot(jobs_opportunity.xmin::text::xid8,%s::pg_snapshot)",
                            [as_of, as_of],
                            output_field=BooleanField(),
                        )
                    )
                elif spec:
                    query = recall(query, spec)
            elif spec and spec.must.role_any and universe is not None:
                # Keep compact references to the full approved population for T17.
                jobs = set()
                for pk, v, digest, job, status, batch in query.values_list(
                    "pk", "version", "content_hash", "job_id", "status", "job__batch"
                ):
                    universe.add(reference(pk, v, digest, job, status, batch))
                    jobs.add(job or pk)
                total = len(jobs)
                query = recall(query, spec)
            rows = list(query.select_related("source", "job").order_by("external_id"))
        rows = [
            row
            for row in rows
            if allowed(row.source, "read")
            and row.version == row.source.policy_version
            and (
                src.pk not in FEEDS
                or (
                    safe_apply(row.link) and row.attribution_url == "https://yubhub.co/"
                )
            )
            and (src.pk not in PARTNERS or reviewed(row))
            and (src.pk != openjobdata.KEY or openjobdata.can_show(row))
            and (src.pk not in FILES or admitted(row))
            and (src.pk != LIVE or valid_pair(row.attribution_url, row.link))
        ]
        if src.pk == "stapply-feishu-hire":
            for posting in rows:
                attach_filing(posting)
        if universe is not None and (total is None or populations is not None):
            universe.update(fingerprint(row) for row in rows)
        results.extend(rows)
        states.append(
            {
                "name": src.label,
                "temporary": src.mode == "temporary",
                "count": total
                if total is not None
                else len({r.job_id or r.pk for r in rows}),
                "last_check": src.checked_at.isoformat() if src.checked_at else None,
                "paused": src.paused,
                "degraded": bool(src.last_error),
            }
        )
    return results, states


def card(
    job: Posting, handle: uuid.UUID, verdict: Verdict | None = None
) -> dict[str, Any]:
    v = verdict or evaluate(job, None)
    place = v.variant
    facts = Facts.model_validate(job.facts)
    size = facts.profile
    profile = (
        (
            f"{size.low:,} 人 · {size.as_of}"
            if size.low == size.high
            else f"{size.low}–{size.high or '不限'} 人 · {size.as_of}"
        )
        if size and assess_size(facts, 1) != UNKNOWN
        else "主体或人数待确认"
    )
    city = (
        "中国 · UTC+8"
        if place.mode == "remote"
        and (place.countries == [] or "CN" in (place.countries or []))
        and (place.offsets == [] or 8 in (place.offsets or []))
        else LOCATIONS.get(place.city, place.city) or "地区待确认"
    )
    live = (
        job.source_id == LIVE
        or job.source_id in FEEDS
        or job.source_id in FILES
        or job.source_id in PARTNERS
    )
    return {
        "id": str(job.pk),
        "title": job.title,
        "company": job.company,
        "city": city,
        "remote": place.mode == "remote",
        "mode": MODES[place.mode],
        "profile": profile,
        "pay": format_pay(place.salary),
        "experience": [
            f"{EXPERIENCE.get(x.scope, x.scope)} · {x.min_months}"
            + (f"–{x.max_months}" if x.max_months is not None else " 以上")
            + " 个月"
            for x in facts.experience
        ],
        "batch": job.job.batch if job.job is not None else 1,
        "reasons": v.reasons,
        "evidence": {
            "parser": facts.parser,
            "variant": place.path,
            "paths": facts.paths,
        },
        "alternatives": [
            {
                "city": LOCATIONS.get(x.city, x.city),
                "mode": MODES[x.mode],
                "pay": format_pay(x.salary),
            }
            for x in facts.variants
            if x != place
        ],
        "skills": job.skills,
        "attribution": CREDIT if job.source_id in FEEDS else job.source.label,
        "source_url": job.attribution_url if live else "",
        "license": openjobdata.LICENSE
        if job.source_id == openjobdata.KEY
        else "https://creativecommons.org/licenses/by/4.0/"
        if job.source_id in FEEDS
        or (job.source_id in PARTNERS and job.source_id != SWEEP)
        else "https://creativecommons.org/publicdomain/zero/1.0/"
        if job.source_id in FILES
        else "",
        "changes": "筛选、字段规范化和去重"
        if job.source_id in FEEDS or job.source_id in PARTNERS
        else "",
        "live": live,
        "temporary": job.source.mode == "temporary",
        "trackable": allowed(job.source, "track"),
        "first_seen": timezone.localtime(job.first_seen or job.checked_at).isoformat(
            timespec="seconds"
        ),
        "employment": facts.employment,
        "checked_at": timezone.localtime(job.checked_at).isoformat(timespec="seconds"),
        "expires_at": timezone.localtime(job.valid_until).isoformat(timespec="seconds"),
        "detail": f"/api/v1/jobs/{job.pk}?search={handle}",
        "view": f"/s/{handle}/{job.pk}/",
        "entry": f"/open/{handle}/{job.pk}/",
    }


def ranked(
    rows: list[Posting], spec: SearchSpec | None, at: datetime
) -> tuple[dict[str, dict[str, Any]], dict[str, int]]:
    grouped: dict[uuid.UUID, list[tuple[Posting, Verdict]]] = {}
    for row in rows:
        grouped.setdefault(row.job_id or row.pk, []).append((row, evaluate(row, spec)))
    records = {}
    failures: dict[str, int] = {}
    for job, members in grouped.items():
        row, best = max(
            members, key=lambda x: (x[1].level, x[1].preference, x[0].checked_at)
        )
        if best.level == FAIL:
            for key, v in best.checks.items():
                if v == FAIL:
                    failures[key] = failures.get(key, 0) + 1
            continue
        if (
            spec
            and spec.must.salary
            and any(
                other.variant.city == best.variant.city
                and other.variant.mode == best.variant.mode
                and other.variant.salary
                and best.variant.salary
                and other.variant.salary != best.variant.salary
                and other.level != best.level
                for _, other in members
            )
        ):
            best.level = UNKNOWN
            best.checks["薪资"] = UNKNOWN
            best.reasons.append("同地薪资来源冲突")
        ranking = rank(row, best, spec, at)
        records[str(job)] = {
            "row": row,
            "best": best,
            "members": members,
            "ranking": ranking,
            "sort": (-best.level, *sort_key(row, ranking, spec)),
        }
    return records, failures


def freeze(s: Snapshot) -> None:
    # PostgreSQL snapshots do not include our own uncommitted writes. Inside
    # a transaction retain the exact member set as in M3.
    if s.spec and s.spec.must.role_any and not connection.in_atomic_block:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_current_snapshot()::text")
            s.db_snapshot = cursor.fetchone()[0]
    rows, _ = permitted_rows(
        s.scope, s.spec, s.fingerprints, s.populations if s.db_snapshot else None
    )
    records, _ = ranked(rows, s.spec, s.at)
    s.order = [
        (uid, records[uid]["best"].state)
        for uid in sorted(records, key=lambda uid: records[uid]["sort"])
    ]


def current(
    s: Snapshot, full: bool = False
) -> tuple[list[Posting], list[dict[str, Any]], bool]:
    keys: set[str] = set()
    populations: dict[str, tuple[int, int, int]] = {}
    rows, states = permitted_rows(
        s.scope,
        None if full else s.spec,
        keys,
        populations if s.db_snapshot else None,
        s.db_snapshot if full else "",
    )
    if full and s.db_snapshot:
        visible = [
            r
            for r in rows
            if r.source_id in s.populations
            and s.populations[r.source_id][0] == r.version
        ]
        return (
            visible,
            states,
            populations != s.populations or not s.fingerprints.issubset(keys),
        )
    return (
        [r for r in rows if fingerprint(r) in s.fingerprints],
        states,
        keys != s.fingerprints or populations != s.populations,
    )


def change(
    request: HttpRequest, handle: uuid.UUID, body: dict[str, Any]
) -> dict[str, Any]:
    key = token(request, handle)
    s = snapshot(request, handle)
    if s.persistent and AgentTask.objects.filter(pk=handle).exists():
        raise Conflict
    if (
        type(body.get("base_revision")) is not int
        or body["base_revision"] != s.revision
    ):
        raise Conflict
    op = body.get("action")
    if not isinstance(op, str) or body.keys() - {
        "action",
        "base_revision",
        "field",
        "value",
        "text",
    }:
        raise ValueError
    if op == "preview":
        proposed = edit(s.spec, body)
        rows, states, changed = current(s, full=True)
        stable = [r for r in rows if r.source.mode == "store"]

        def ids(query: SearchSpec | None) -> set[str]:
            records, _ = ranked(stable, query, s.at)
            return {k for k, r in records.items() if r["best"].state == "matches"}

        return {
            "added": len(ids(proposed) - ids(s.spec)),
            "scope": "cached_subset",
            "revision": s.revision,
            "field": body["field"],
            "partial": changed
            or s.scope != "demo"
            or any(x["temporary"] for x in states),
        }
    if op == "supplement":
        s.progress = supplement.fetch_slice(s.scope)
    # A full queue of detail checks can outlast the former 30-second edit lock.
    if not cache.add(key + ":edit", True, timeout=TTL):
        raise Conflict
    try:
        if snapshot(request, handle).stamp != s.stamp:
            raise Conflict
        original_stamp = s.stamp
        if op != "supplement":
            spec = s.spec
            if op == "undo":
                if not s.history:
                    raise ValueError("nothing to undo")
                spec = s.history.pop()
            elif op != "refresh":
                spec = edit(s.spec, body)
                s.history = [*s.history, s.spec][-10:]
            revision = s.revision + int(op != "refresh")
            if spec:
                spec = spec.model_copy(update={"revision": revision})
            previous = s
            s = Snapshot(
                previous.scope,
                spec,
                revision,
                previous.history,
                persistent=previous.persistent,
            )
            if (
                spec
                and (previous.web is not None or previous.expired_web)
                and not private_text(str(body.get("text", "")))
            ):
                if (
                    previous.spec
                    and spec.must == previous.spec.must
                    and op != "refresh"
                ):
                    s.web = previous.web
                    s.web_at = previous.web_at
                    s.expired_web = previous.expired_web
                else:
                    s.fetch_web(spec)
                    if (
                        s.persistent
                        and op == "refresh"
                        and previous.web_at
                        and not s.web_at
                    ):
                        s.web = previous.web
                        s.web_at = previous.web_at
                        s.refresh_failed = True
            freeze(s)
        if s.persistent and op != "supplement":
            session = history.owned(request).filter(pk=handle, stamp=original_stamp)
            if not session.update(**history.values(s)):
                raise Conflict
        cache.set(key, s, timeout=PAGE_TTL if s.persistent else TTL)
    finally:
        cache.delete(key + ":edit")
    return result(request, handle, first=True)


def result(
    request: HttpRequest,
    handle: uuid.UUID,
    first: bool = False,
    job_id: uuid.UUID | None = None,
    *,
    for_page: bool = False,
) -> dict[str, Any]:
    s = snapshot(request, handle)
    spec = s.spec
    rows, states, changed = current(s)
    records, failures = ranked(rows, spec, s.at)

    # Keep original page slots even after a withdrawal. No late insertion or reflow.
    def cursor(offset: int) -> str:
        return signing.dumps(
            [s.stamp, s.revision, offset, *s.order[offset]], salt=token(request, handle)
        )

    start = 0
    if not first and "cursor" in request.GET:
        try:
            stamp, revision, start, uid, group = signing.loads(
                request.GET["cursor"],
                salt=token(request, handle),
                max_age=PAGE_TTL if s.persistent else TTL,
            )
            if (
                stamp != s.stamp
                or revision != s.revision
                or s.order[start] != (uid, group)
            ):
                raise Conflict
        except (signing.BadSignature, IndexError, TypeError) as exc:
            raise Conflict from exc
    if job_id:
        for pos, (uid, _) in enumerate(s.order):
            if uid in records and records[uid]["row"].pk == job_id:
                start = pos // 10 * 10
                break
        else:
            raise Http404
    visible = [
        (uid, g)
        for uid, g in s.order
        if uid in records and records[uid]["best"].state == g
    ]
    url = f"/api/v1/searches/{handle}"
    data: dict[str, Any] = {
        "id": str(handle),
        "url": url,
        "revision": s.revision,
        "scope": s.scope,
        "web": s.web,
        "spec": public_spec(spec) if spec else None,
        "matches": [],
        "uncertain": [],
        "sources": states,
        "coverage": "sample_only",
        "supplement": s.progress,
        "snapshot": s.stamp,
        "updates": changed,
        "ranking_version": VERSION,
        "can_undo": bool(s.history),
        "page": start // 10 + 1,
        "pages": (len(s.order) + 9) // 10,
        "previous_cursor": cursor(start - 10) if start else "",
        "next_cursor": cursor(start + 10) if start + 10 < len(s.order) else "",
        "funnel": {
            "considered": len({x.job_id or x.pk for x in rows}),
            "excluded": len({x.job_id or x.pk for x in rows}) - len(records),
            "conflicts": failures,
        },
    }
    if for_page:
        data["expired_web"] = s.expired_web
        data["web_at"] = s.web_at
        data["refresh_failed"] = s.refresh_failed
        data["persistent"] = s.persistent
    page = s.order[start : start + 10]
    favorites = (
        set(
            Marker.objects.filter(
                owner_id=request.user.pk,
                kind="favorite",
                posting_id__in=[
                    records[uid]["row"].pk for uid, _ in page if uid in records
                ],
            ).values_list("posting_id", flat=True)
        )
        if request.user.is_authenticated
        else set()
    )
    for uid, g in page:
        if uid not in records or records[uid]["best"].state != g:
            continue
        info = records[uid]
        row = info["row"]
        item = card(row, handle, info["best"]) | info["ranking"]
        if for_page:
            # Keep typed facts for display without changing the JSON contract.
            item["pay_info"] = info["best"].variant.salary
            item["experience_info"] = row.facts.get("experience", [])
        item["favorite"] = row.pk in favorites
        entries = {}
        for member, outcome in info["members"]:
            if outcome.level != FAIL:
                k = (member.source_id, member.link or str(member.pk))
                if k not in entries or member.pk == row.pk:
                    entries[k] = {
                        "source": member.source.label,
                        "entry": f"/open/{handle}/{member.pk}/",
                    }
        item["entries"] = list(entries.values())
        data[g].append(item)
    data["total"] = len(visible)
    data["match_count"] = sum(g == "matches" for _, g in visible)
    data["uncertain_count"] = len(visible) - data["match_count"]
    if not rows and not any(x["count"] for x in states):
        data["status"] = (
            "unavailable" if any(x["degraded"] for x in states) else "uncovered"
        )
    elif data["match_count"]:
        data["status"] = "ready"
    else:
        data["status"] = "uncertain" if visible else "empty"
    return data


def resolve(request: HttpRequest, handle: uuid.UUID, job_id: uuid.UUID) -> Posting:
    s = snapshot(request, handle)
    rows, _, _ = current(s)
    for job in rows:
        if (
            job.pk == job_id
            and match(job, s.spec) != "exclude"
            and allowed(job.source, "entry")
            and job.valid_until > timezone.now()
        ):
            return job
    raise Http404
