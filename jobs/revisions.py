"""Allowlisted edits and optimistic session revisions."""

from typing import Any

from . import deepseek
from .contracts import Input, Must, SearchSpec
from .natural import understand


def edit(spec: SearchSpec | None, data: dict[str, Any]) -> SearchSpec | None:
    op = data["action"]
    if op == "edit" and "text" in data:
        text = data["text"]
        if not isinstance(text, str) or data.keys() - {
            "text",
            "base_revision",
            "action",
        }:
            raise ValueError
        if deepseek.limit() > 0:
            text = Input(text=text).text or ""
            text = deepseek.review(text, context={"edit": bool(spec)}, aliases=True)
        return understand(text, spec)
    body: dict[str, Any] = (
        spec.model_dump(exclude_defaults=True) if spec else {"must": {}}
    )
    must = body.setdefault("must", {})
    key = data.get("field")
    if not isinstance(key, str):
        raise TypeError
    if op in ("preview", "remove"):
        field, _, index = key.partition(".")
        if field not in must or field not in Must.model_fields:
            raise ValueError("not removable")
        if index:
            if (
                field not in ("skills_all", "skills_any", "languages_all")
                or not index.isdecimal()
                or int(index) >= len(must[field])
            ):
                raise ValueError
            must[field].pop(int(index))
            if not must[field]:
                del must[field]
        elif (
            field in ("skills_all", "skills_any", "languages_all")
            and len(must[field]) > 1
        ):
            raise ValueError("choose one group")
        else:
            del must[field]
        if not must:
            if body.get("prefer") or body.get("exclude") or body.get("candidate"):
                raise ValueError("last condition")
            return None
    elif op == "edit":
        value = data["value"]
        if key in Must.model_fields:
            must[key] = value
            if key == "employee_min":
                body["prefer"] = [
                    p for p in body.get("prefer", []) if p["field"] != "employee_count"
                ]
        elif key in ("candidate", "sort", "prefer", "exclude"):
            body[key] = value
        elif key == "check_declared_experience":
            body.setdefault("candidate", {})[key] = value
        else:
            raise ValueError("invalid edit")
    elif op == "prefer" and key == "employee_min":
        body["prefer"] = [
            p for p in body.get("prefer", []) if p["field"] != "employee_count"
        ] + [{"field": "employee_count", "min": must.pop(key)}]
    else:
        raise ValueError("invalid operation")
    return SearchSpec.model_validate(body)


def labels(spec: SearchSpec | None) -> dict[str, str]:
    if not spec:
        return {}
    from .contracts import CITIES, ROLES

    q = spec.must
    fields = {}
    if q.role_any:
        fields["role_any"] = " / ".join(ROLES.get(k, (k,))[0] for k in q.role_any)
    if q.work_options_any:
        options = []
        for x in q.work_options_any:
            location = "/".join(k for k, v in CITIES.items() if v in x.city_any)
            if x.remote:
                location += (
                    "全远程"
                    + (" · " + x.country if x.country else "")
                    + (f" UTC{x.utc_offset:+g}" if x.utc_offset is not None else "")
                )
            elif x.onsite_only:
                location += " · 现场"
            elif x.remote is False:
                location += " · 现场或混合"
            options.append(location)
        fields["work_options_any"] = " 或 ".join(options)
    if q.skills_all:
        for i, skill in enumerate(q.skills_all):
            fields[f"skills_all.{i}"] = skill
    if q.skills_any:
        for i, group in enumerate(q.skills_any):
            fields[f"skills_any.{i}"] = " 或 ".join(group)
    if q.salary:
        pay = q.salary
        unit = {"month": "月", "year": "年", "hour": "小时"}[pay.period]
        fields["salary"] = (
            unit
            + ("基本工资" if pay.basis == "base" else "总包")
            + ("下限" if pay.compare == "floor" else "上限")
            + f" ≥ {pay.min} {pay.currency}"
        )
    if q.employee_min:
        fields["employee_min"] = f"至少 {q.employee_min} 人"
    if q.employment_any:
        fields["employment_any"] = " / ".join(
            {
                "full_time": "全职",
                "part_time": "兼职",
                "intern": "实习",
                "contract": "合同制",
            }[x]
            for x in q.employment_any
        )
    if q.experience:
        yrs = q.experience
        fields["experience"] = (
            f"{yrs.scope} 要求 {yrs.min_months}"
            + (f"–{yrs.max_months}" if yrs.max_months else " 以上")
            + " 个月"
        )
    if q.languages_all:
        for i, language in enumerate(q.languages_all):
            fields[f"languages_all.{i}"] = "语言 " + language
    return fields
