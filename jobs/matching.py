"""Evaluate every location in isolation. A missing fact cannot erase a contradiction."""

import calendar
from dataclasses import dataclass, field
from datetime import date

from django.utils import timezone

from .contracts import ROLES, Floor, SearchSpec, Work
from .facts import Facts, Pay, Variant
from .models import Posting

PASS, UNKNOWN, FAIL = 2, 1, 0


@dataclass
class Verdict:
    level: int
    variant: Variant
    reasons: list[str]
    preference: int = 0
    checks: dict[str, int] = field(default_factory=dict)

    @property
    def state(self) -> str:
        return ("exclude", "uncertain", "matches")[self.level]


def salary(pay: Pay | None, target: Floor) -> int:
    if (
        not pay
        or pay.estimated
        or (pay.currency, pay.period, pay.basis)
        != (target.currency, target.period, target.basis)
    ):
        return UNKNOWN
    if pay.high is not None and pay.high < target.min:
        return FAIL
    value = pay.low if target.compare == "floor" else pay.high or pay.low
    return PASS if value is not None and value >= target.min else UNKNOWN


def location(v: Variant, path: Work) -> int:
    results = [PASS]
    if path.city_any:
        results.append(
            UNKNOWN if not v.city else PASS if v.city in path.city_any else FAIL
        )
    if path.remote is not None:
        results.append(
            UNKNOWN
            if v.mode == "unknown"
            else PASS
            if (v.mode == "remote") == path.remote
            else FAIL
        )
    if path.onsite_only:
        results.append(
            UNKNOWN if v.mode == "unknown" else PASS if v.mode == "onsite" else FAIL
        )
    if v.partial_countries and path.country and path.country not in (v.countries or []):
        results.append(UNKNOWN)
    elif path.country:
        results.append(
            UNKNOWN
            if v.countries is None
            else PASS
            if not v.countries or path.country in v.countries
            else FAIL
        )
    for wanted, choices in ((path.utc_offset, v.offsets),):
        if wanted is not None:
            results.append(
                UNKNOWN
                if choices is None
                else PASS
                if not choices or wanted in choices
                else FAIL
            )
    return min(results)


def size(f: Facts, minimum: int) -> int:
    p = f.profile
    if not p or not p.trusted or p.entity != f.entity:
        return UNKNOWN
    today = timezone.localdate()
    year, m = divmod(today.year * 12 + today.month - 1 - 18, 12)
    cutoff = date(year, m + 1, min(today.day, calendar.monthrange(year, m + 1)[1]))
    if not cutoff <= date.fromisoformat(p.as_of) <= today:
        return UNKNOWN
    if p.low >= minimum:
        return PASS
    return FAIL if p.high is not None and p.high < minimum else UNKNOWN


def evaluate(row: Posting, spec: SearchSpec | None) -> Verdict:
    f = Facts.model_validate(row.facts)
    options = f.variants or [
        Variant(city=row.city, mode="remote" if row.remote else "onsite")
    ]
    if not spec:
        return Verdict(PASS, options[0], [])
    q = spec.must
    checks: dict[str, int] = {}
    if q.role_any:
        checks["职位"] = (
            PASS
            if any(
                t.casefold() in row.title.casefold()
                for k in q.role_any
                for t in ROLES.get(k, (k,))
            )
            else FAIL
        )
    known = {s.casefold() for s in row.skills}
    for group in [[s] for s in q.skills_all] + q.skills_any:
        checks["技能 " + " / ".join(group)] = (
            PASS
            if any(s.casefold() in known for s in group)
            else FAIL
            if f.skills_complete
            else UNKNOWN
        )
    if q.employment_any:
        checks["合同类型"] = (
            UNKNOWN
            if not f.employment
            else PASS
            if f.employment in q.employment_any
            else FAIL
        )
    for language in q.languages_all:
        checks["工作语言 " + language] = PASS if language in f.languages else UNKNOWN
    for x in spec.exclude:
        if x.field == "engagement":
            check = (
                UNKNOWN
                if f.engagement is None
                else FAIL
                if f.engagement == x.value
                else PASS
            )
        elif x.field == "company":
            check = FAIL if x.value.casefold() in row.company.casefold() else PASS
        else:
            check = (
                FAIL
                if x.value.casefold() in known
                else PASS
                if f.skills_complete
                else UNKNOWN
            )
        checks["排除 " + x.value] = check
    if q.employee_min:
        checks["公司人数"] = size(f, q.employee_min)
    if q.experience:
        wanted = q.experience
        levels = []
        for exp in f.experience:
            if exp.scope != wanted.scope:
                continue
            if (exp.max_months is not None and exp.max_months < wanted.min_months) or (
                wanted.max_months is not None and exp.min_months > wanted.max_months
            ):
                levels.append(FAIL)
            elif exp.min_months >= wanted.min_months and (
                wanted.max_months is None
                or (exp.max_months is not None and exp.max_months <= wanted.max_months)
            ):
                levels.append(PASS)
            else:
                levels.append(UNKNOWN)
        checks["岗位年限"] = min(levels, default=UNKNOWN)
    if spec.candidate.check_declared_experience:
        experience = {x.scope: x.months for x in spec.candidate.experience}
        if not f.experience:
            checks["年限要求"] = UNKNOWN
        for exp in f.experience:
            actual = experience.get(exp.scope)
            name = "个人经验 " + exp.scope
            checks[name] = min(
                checks.get(name, PASS),
                UNKNOWN
                if actual is None
                else PASS
                if actual >= exp.min_months
                else FAIL,
            )
    preference = sum(
        p.weight
        for p in spec.prefer
        if (p.field == "employee_count" and size(f, p.min) == PASS)
        or (p.field == "skill" and p.value.casefold() in known)
    )
    outcomes = []
    for v in options:
        local = checks.copy()
        if q.work_options_any:
            local["工作地点与方式"] = max(location(v, x) for x in q.work_options_any)
        if q.salary:
            local["薪资"] = salary(v.salary, q.salary)
        outcomes.append(
            Verdict(
                min(local.values(), default=PASS),
                v,
                [k for k, r in local.items() if r == UNKNOWN],
                preference
                + sum(
                    p.weight
                    for p in spec.prefer
                    if p.field == "salary" and salary(v.salary, p.value) == PASS
                ),
                local,
            )
        )
    return max(outcomes, key=lambda out: (out.level, out.preference))
