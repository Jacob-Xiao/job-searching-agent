"""Conservative extraction from the free dataset. Retain facts and paths only."""

import hashlib
import re
from typing import Any

# A single unambiguous general requirement. Never infer from a date, project
# duration, preferred skill, or a degree-dependent alternative.
YEARS = re.compile(
    r"(?<![.\d])([1-9]|[12]\d)(?:年以上|年及以上|\+年|[-~至–](\d{1,2})年)(?:的)?(相关)?工作经验"
)
EN_YEARS = re.compile(
    r"(?<![\w.+~–/-])([1-9]|[12]\d)\+?\s+years?['’]?\s+(?:of\s+)?"
    r"((?:relevant|industry|professional|work|working|professional work)\s+)?experience\b",
    re.IGNORECASE,
)


def english_requirement(text: str) -> tuple[str, int] | None:
    text = text.replace("**", "")
    if len(re.findall(r"\d+\+?\s*(?:years?|yrs?\b|年)", text, re.IGNORECASE)) != 1:
        return None
    m = EN_YEARS.search(text)
    if not m:
        return None
    before = text[: m.start()]
    sentence = re.split(r"[.;\n]", before)[-1]
    after = re.split(r"[.;\n]", text[m.end() :])[0].strip()
    if (
        re.search(
            r"\b(?:preferred|nice to have|desirable|optional|ideally|bonus)\b",
            before,
            re.IGNORECASE,
        )
        or re.search(
            r"\b(?:or|no|not|up to|less than|about|over|more than|without|between|to|plus|maximum)\b|[-–~]\s*$",
            sentence,
            re.IGNORECASE,
        )
        or re.search(
            r"\b(?:preferred|ideally|equivalent|optional|plus|or|desired|advantage|preferably)\b",
            after,
            re.IGNORECASE,
        )
    ):
        return None
    qualifier = (m[2] or "").strip().lower()
    if not after and qualifier in (
        "work",
        "working",
        "professional",
        "professional work",
    ):
        scope = "general"
    elif re.fullmatch(r"in software development", after, re.IGNORECASE):
        scope = "development"
    elif re.match(
        r"(?:in|with|as|working|managing|building|developing)\s+\w",
        after,
        re.IGNORECASE,
    ) or (not after and qualifier in ("industry", "relevant")):
        scope = "role_specific"
    else:
        return None
    return scope, int(m[1]) * 12


PAY = re.compile(
    r"(月基本工资|基本月薪|月薪|年薪)[:：]?(?:人民币)?(\d{1,6})(万|[kK]|元)?(?:[-~至–](\d{1,6})(万|[kK]|元)?)?(?:元)?(?:/([年月]))?(?=$|[。；;，,\n])"
)
SCALE = {"万": 10000, "K": 1000, "k": 1000, "元": 1}


def pay(d: str) -> dict[str, Any] | None:
    matches = PAY.findall(d)
    if len(matches) != 1 or re.search(
        r"预估|预计|(?:平均|最高|最低|试用期|实习期|参考|起步|综合|可达)(?:月基本工资|基本月薪|月薪|年薪)|美元|港币|港元|日元|欧元",
        d,
    ):
        return None
    kind, lo, a, hi, b, period = matches[0]
    if (
        (period and period != ("年" if kind == "年薪" else "月"))
        or not (b or a)
        or (hi and not b)
    ):
        return None
    low = int(lo) * SCALE[a or b]
    high = int(hi or lo) * SCALE[b or a]
    if not 1000 <= low <= high <= 10000000:
        return None
    return {
        "currency": "CNY",
        "low": low,
        "high": high,
        "period": "year" if kind == "年薪" else "month",
        "basis": "base" if "基本" in kind else "unknown",
    }


def extract(row: dict[str, Any]) -> dict[str, Any]:
    raw = row.get("description")
    d = (
        re.sub(r"[ \t\r\u3000]+", "", raw)
        if isinstance(raw, str) and len(raw) < 60000
        else ""
    )
    proof = {}
    exp = []
    matches = YEARS.findall(d)
    if (
        len(matches) == 1
        and not re.search(
            r"优先|加分|更佳|不要求|无需|可放宽|或以上学历.{0,16}\d年|不限经验|经验不限|应届生亦可|工作经验或|工作经验可替代",
            d,
        )
        and len(re.findall(r"\d+(?:[-~至–]\d+)?年.{0,15}经验", d)) == 1
    ):
        lo, hi, related = matches[0]
        if not hi or int(lo) <= int(hi) <= 30:
            exp = [
                {
                    "scope": "role_specific" if related else "general",
                    "min_months": int(lo) * 12,
                    **({"max_months": int(hi) * 12} if hi else {}),
                }
            ]
            proof["experience"] = "description / 工作经验年限"
    if (
        not matches
        and isinstance(raw, str)
        and d
        and (requirement := english_requirement(raw))
    ):
        scope, months = requirement
        exp = [{"scope": scope, "min_months": months}]
        proof["experience"] = "description / years of experience"
    mode = row.get("workplace_type") or "unknown"
    if mode != "unknown":
        proof["mode"] = "workplace_type"
    choices = {
        m
        for m, pattern in [
            (
                "onsite",
                r"(?:需|必须|要求|办公方式[:：])(?:线下坐班|现场办公|到岗办公|到办公室坐班)",
            ),
            ("hybrid", r"(?:实行|采用|办公方式[:：])混合办公"),
        ]
        if re.search(pattern, d)
    }
    if re.search(
        r"不需|无需|无需到岗|无需坐班|不坐班|不要求|远程办公|居家办公|非现场办公", d
    ):
        choices.clear()
    if len(choices) == 1:
        declared = choices.pop()
        if mode == "unknown":
            mode = declared
            proof["mode"] = "description / 办公方式"
        elif mode != declared:
            mode = "unknown"
            proof["mode"] = "workplace_type / description 冲突"
    salary = pay(d)
    if salary:
        proof["salary"] = "description / 薪资金额与周期"
    if row.get("salary_min") is not None or row.get("salary_max") is not None:
        salary = None
        proof.pop("salary", None)
        lo, hi = row.get("salary_min"), row.get("salary_max")
        if (
            row.get("salary_currency") == "CNY"
            and row.get("salary_period") in {"MONTH", "YEAR"}
            and isinstance(lo, (float, int))
            and isinstance(hi, (float, int))
            and all(
                type(v) in (float, int) and 0 < v <= 10000000 and int(v) == v
                for v in (lo, hi)
            )
            and lo <= hi
        ):
            salary = {
                "currency": "CNY",
                "period": row["salary_period"].lower(),
                "low": int(lo),
                "high": int(hi),
                "basis": "unknown",
            }
            proof["salary"] = (
                "salary_min / salary_max / salary_period / salary_currency"
            )
    profile = None
    company = row.get("company")
    if company in PROFILES:
        n, document = PROFILES[company]
        profile = {
            "entity": hashlib.sha256(company.casefold().strip().encode()).hexdigest(),
            "low": n,
            "high": n,
            "as_of": "2025-12-31",
            "reference": document,
            # Only the per-entry reviewer can confirm the hiring entity.
            "trusted": False,
        }
        proof["profile"] = "2025 年报 · 母公司在职员工数 · " + document
    return {
        "profile": profile,
        "experience": exp,
        "mode": mode,
        "salary": salary,
        "proof": proof,
    }


# Filing identifiers and PDF page numbers, not group or brand headcounts.
PROFILES = {
    "杭州泰格医药科技股份有限公司": (1819, "2026-03-31/1225051947.PDF#page=48"),
    "用友网络科技股份有限公司": (9355, "2026-04-18/1225120765.PDF#page=56"),
    "北汽福田汽车股份有限公司": (16637, "2026-04-25/1225194454.PDF#page=53"),
    "京东方科技集团股份有限公司": (2939, "2026-04-01/1225068510.PDF#page=48"),
    "杭州当虹科技股份有限公司": (369, "2026-04-22/1225138026.PDF#page=70"),
}
