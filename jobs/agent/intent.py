"""Preserve user constraints across turns, independently of planner output."""

import re
from typing import Any

from ..contracts import CITIES, ROLES, Exclusion, Floor
from ..deepseek import private_text
from ..natural import Clarify, salary_term
from .contracts import Plan, Requirement


def safe_input(text: object) -> bool:
    return (
        isinstance(text, str)
        and 0 < len(text.strip()) <= 500
        and not private_text(text)
        and not re.search(
            r"密码|密钥|邮箱|联系我|[a-z0-9_-]{24,}|[\x00-\x08]", text, re.IGNORECASE
        )
    )


def interpret(data: dict[str, Any], text: str, previous: dict[str, Any]) -> Plan:
    plan = Plan.model_validate(data)
    if private_text(plan.model_dump_json()):
        raise ValueError("private plan")
    if previous:
        old = Plan.model_validate(previous)
        # An answer may add information, but not silently remove a confirmed filter.
        if old.spec:
            if not plan.spec:
                raise ValueError("removed spec")
            for key, val in old.spec.must.model_dump(exclude_defaults=True).items():
                if val != plan.spec.must.model_dump(exclude_defaults=True).get(key):
                    raise ValueError("changed condition")
            if (
                not all(x in plan.spec.exclude for x in old.spec.exclude)
                or not all(x in plan.spec.prefer for x in old.spec.prefer)
                or (
                    old.spec.candidate.experience
                    and old.spec.candidate != plan.spec.candidate
                )
            ):
                raise ValueError("changed profile")
        for req in old.requirements:
            if req not in plan.requirements:
                plan.requirements.append(req)
        for entry in old.profile:
            if entry not in plan.profile:
                plan.profile.append(entry)
    if plan.spec:
        if plan.spec.revision != 1:
            raise ValueError("revision")
        for role in plan.spec.must.role_any:
            if (
                role not in ROLES
                and role not in text
                and role
                not in (previous.get("spec") or {}).get("must", {}).get("role_any", [])
            ):
                raise ValueError("invented role")
    # Preserve explicit, unambiguous constraints even if extraction missed a clause.
    for clause in re.split(r"[，,。；;！\n]", text):
        clause = clause.strip()
        if not clause:
            continue
        soft = bool(re.search("最好|优先|希望|偏好|加分", clause)) and not re.search(
            "硬要求|必须|至少|底线", clause
        )
        if plan.spec and not soft:
            for token, value in (
                ("外包", "outsourced"),
                ("劳务派遣", "dispatch"),
                ("外驻", "onsite_vendor"),
            ):
                if re.search("(?:不要|排除|不接受|不考虑|拒绝)" + token, clause):
                    exclusion = Exclusion(field="engagement", value=value)
                    if exclusion not in plan.spec.exclude:
                        plan.spec.exclude.append(exclusion)
            if re.search("基本工资|总包", clause) and re.search(
                "至少|最低|不低于|下限", clause
            ):
                try:
                    salary = salary_term(clause)
                except Clarify:
                    salary = None
                if salary:
                    exact = Floor.model_validate(salary)
                    if plan.spec.must.salary and plan.spec.must.salary != exact:
                        raise ValueError("salary differs from input")
                    plan.spec.must.salary = exact
        # Schedule and travel terms have no equivalent in SearchSpec.
        terms = re.findall(
            r"双休|单休|大小周|加班|出差|通勤|五险一金|夜班|周末|周[六日]|调休|弹性工作",
            clause,
        )
        if any(
            not any(
                term in r.text and r.check != "structured" for r in plan.requirements
            )
            for term in terms
        ):
            plan.requirements.append(
                Requirement(
                    text=clause
                    if len(clause) <= 120
                    else "、".join(dict.fromkeys(terms)),
                    priority="preferred" if soft else "required",
                    check="browser",
                )
            )
    return Plan.model_validate(plan.model_dump())


def headline(plan: Plan) -> str:
    if not plan.spec:
        return "智能寻岗 · 确认条件"
    must = plan.spec.must
    codes = {code for w in must.work_options_any for code in w.city_any}
    places = "或".join(city for city, code in CITIES.items() if code in codes)
    roles = "或".join(ROLES.get(k, (k,))[0] for k in must.role_any)
    return ("智能寻岗 · " + (places + roles or "组合条件"))[:200]
