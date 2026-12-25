"""Presentation only. Match decisions and ranking come from the search snapshot."""

from typing import Any

from .contracts import SearchSpec
from .facts import Pay

EMPLOYMENT = {
    "full_time": "全职",
    "part_time": "兼职",
    "intern": "实习",
    "contract": "合同制",
}


SKILL_NAMES = {
    "python": "Python",
    "fastapi": "FastAPI",
    "sql": "SQL",
    "javascript": "JavaScript",
    "c++": "C++",
    "sap": "SAP",
    "node.js": "Node.js",
}


def _skill(name: str) -> str:
    return SKILL_NAMES.get(name.casefold(), name)


def _salary(row: dict[str, Any]) -> None:
    pay: Pay | None = row["pay_info"]
    row["salary"] = row["pay"].replace("CNY ", "¥", 1)
    row["short_pay"] = row["salary"]
    if not pay or not (pay.low or pay.high):
        row["short_pay"] = "薪资待核实"
        return
    if (
        pay.currency == "CNY"
        and pay.period == "month"
        and pay.basis == "base"
        and not pay.estimated
        and pay.low
        and pay.high
    ):
        amounts = [pay.low] if pay.low == pay.high else [pay.low, pay.high]
        if all(n % 1000 == 0 for n in amounts):
            amount = "–".join(str(n // 1000) for n in amounts) + "K"
        else:
            amount = "¥" + "–".join(f"{n:,}" for n in amounts)
        row["short_pay"] = amount + "/月"
        row["price"] = "¥" + "–".join(f"{n:,}" for n in amounts)
        row["basis"] = "基本工资"
        if pay.payments:
            row["short_pay"] += f" · {pay.payments}薪"
            row["basis"] += f" · {pay.payments}薪"


def _compare(
    row: dict[str, Any], fields: dict[str, str], spec: SearchSpec
) -> list[tuple[str, str, str, str]]:
    pay: Pay | None = row["pay_info"]
    target = spec.must.salary
    price = row["salary"]
    if (
        target
        and target.compare == "floor"
        and (target.currency, target.period, target.basis) == ("CNY", "month", "base")
        and pay
        and (pay.currency, pay.period, pay.basis) == ("CNY", "month", "base")
        and not pay.estimated
        and pay.low
    ):
        price = f"¥{pay.low:,} 起"
        if "薪资" in row["reasons"] and pay.high and pay.low < target.min <= pay.high:
            row["salary_gap"] = f"¥{target.min - pay.low:,}"
            row["salary_goal"] = f"¥{target.min:,}"

    city_only = all(
        x.city_any and x.remote is None and not x.country and x.utc_offset is None
        for x in spec.must.work_options_any
    )
    place = row["city"] if city_only else row["city"] + " · " + row["mode"]
    actual = {
        "职位": ("role_any", row["title"]),
        "工作地点与方式": ("work_options_any", place),
        "合同类型": ("employment_any", row["contract"]),
        "公司人数": ("employee_min", row["profile"]),
        "薪资": ("salary", price),
        "岗位年限": ("experience", "、".join(row["experience"])),
    }
    checks = []
    known = {s.casefold(): s for s in row["skills"]}
    for name, state in row["checks"].items():
        key, value = actual.get(name, ("", ""))
        goal = fields.get(key, name)
        if name == "工作地点与方式" and city_only:
            name = "工作地点"
        elif name == "薪资" and goal.startswith("月基本工资 ≥"):
            name, goal = "月基本工资", goal.removeprefix("月基本工资 ")
        elif name.startswith("技能 "):
            goal = name.removeprefix("技能 ")
            value = " / ".join(
                known[s.casefold()] for s in goal.split(" / ") if s.casefold() in known
            )
            goal = " 或 ".join(_skill(s) for s in goal.split(" / "))
            name = "必备技能"
        elif not key:
            name = "其他条件"
        checks.append((name, goal, value or state, state))
    return sorted(checks, key=lambda item: not item[0].startswith("工作地点"))


def page_context(data: dict[str, Any], spec: SearchSpec | None) -> dict[str, Any]:
    fields = {}
    for key, label in data["fields"].items():
        if key.startswith(("skills_all.", "skills_any.")):
            label = " 或 ".join(_skill(s) for s in label.split(" 或 "))
        elif key == "work_options_any":
            label = label.replace("/", "或")
        fields[key] = label
    if spec and (goal := spec.must.salary) and goal.currency == "CNY":
        fields["salary"] = fields["salary"].replace(f"{goal.min} CNY", f"¥{goal.min:,}")
        if goal.compare == "floor":
            fields["salary"] = fields["salary"].replace("下限 ≥", " ≥")
    for row in data["matches"] + data["uncertain"]:
        _salary(row)
    selected = data["selected"]
    if selected:
        selected["contract"] = EMPLOYMENT.get(selected["employment"], "")
        for i, exp in enumerate(selected["experience_info"]):
            if exp["scope"] == "general":
                low, high = exp["min_months"], exp.get("max_months")
                unit = 12 if low % 12 == (high or 0) % 12 == 0 else 1
                years = f"{low // unit}"
                if high is not None:
                    years += f"–{high // unit}"
                years += " 年" if unit == 12 else " 个月"
                selected["experience"][i] = (
                    years if high is not None else years + "及以上"
                )
        selected["skills"] = [_skill(s) for s in selected["skills"]]
        if spec:
            selected["comparison"] = _compare(selected, fields, spec)
    heading = fields.get("role_any") or next(iter(fields.values()), "搜索结果")
    if fields.get("skills_all.0") and "role_any" in fields:
        role = heading.removesuffix("工程师") or heading
        heading = f"{fields['skills_all.0']} {role}"
    web = data["web"] or {}
    return {
        "fields": fields,
        "heading": heading,
        "show_web": bool(web.get("items") and not selected),
        "web_total": sum(site.get("returned", 0) for site in web.get("platforms", [])),
    }
