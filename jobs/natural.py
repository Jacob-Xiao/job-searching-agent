"""Bounded bilingual rules for user text. No provider text or tools are executed."""

import re
from typing import Any

from .contracts import CITIES, ROLES, SKILLS, SearchSpec, public_spec


class Clarify(ValueError):
    def __init__(self, *items: str):
        self.items = list(items)
        super().__init__(" ".join(items))


def salary_term(text: str) -> dict[str, Any] | None:
    amount = re.search(
        r"(?<![\d.])(\d{1,8}(?:\.\d{1,2})?)\s*(万|k|元|美元|人民币|usd|cny|eur)(?![a-z])",
        text,
    )
    if not amount:
        return None
    currency = [
        c
        for c, m in (
            ("CNY", "人民币|cny|(?<!美)(?<!欧)元|￥"),
            ("USD", "美元|usd"),
            ("EUR", "欧元|eur"),
        )
        if re.search(m, text)
    ]
    period = [
        p
        for p, m in (
            ("month", "月|monthly"),
            ("year", "年薪|年收入|annual|/年"),
            ("hour", "时薪|/小时|hourly"),
        )
        if re.search(m, text)
    ]
    if (
        len(currency) != 1
        or len(period) != 1
        or re.search("不超过|至多|(?<!不)低于(?!.*以上)|[-~至–]\\s*\\d", text)
    ):
        raise Clarify("请确认薪资下限的金额、币种、周期和基本工资或总包口径。")
    return {
        "currency": currency[0],
        "period": period[0],
        "basis": "total" if "总包" in text else "base",
        "min": round(float(amount[1]) * {"万": 10000, "k": 1000}.get(amount[2], 1)),
        "compare": "ceiling" if "上限达到" in text else "floor",
    }


def without_greeting(raw: str) -> str:
    raw = re.sub(
        r"^\s*(?:你好|您好|hello\b|hi\b)[呀啊吗]?[，,。！!？?\s]*",
        "",
        raw,
        flags=re.IGNORECASE,
    )
    if not raw.strip():
        raise Clarify("请补充求职条件，例如你想找的职位或工作城市。")
    return raw


def understand(
    raw: str, base: SearchSpec | None = None, *, reviewed: bool = False
) -> SearchSpec:
    raw = without_greeting(raw)
    text = re.sub(r"(?<=\d),(?=\d{3}\b)", "", raw.strip().casefold())
    if re.search("全职|full[ -]?time", text) and re.search("兼职|part[ -]?time", text):
        raise Clarify("请分开指定全职或兼职。")
    if re.search(r"不要|排除|不接受|不考虑|拒绝|exclude", text) and any(
        re.search(
            r"(?:不要|排除|不接受|不考虑|拒绝|exclude)\s*" + re.escape(term), text
        )
        for aliases in ROLES.values()
        for term in aliases
    ):
        raise Clarify("请通过表单指定接受的职位。")
    if re.search(
        r"不考虑|不能|无须|[<>]|\bnot\b|不要.*(?:员工|公司|经验)|不接受.*(?:工资|薪资)",
        text,
    ):
        raise Clarify("请确认排除条件，当前不会自动放宽。")
    if not text or len(text) > 500:
        raise Clarify("请输入 1 到 500 个字符。")
    if "不接受外包" in text and "外包用工" not in text:
        raise Clarify("请明确要排除外包用工、劳务派遣或外驻。")
    if re.search(
        r"(?:不在|排除|不要|不去|除了|不考虑)(?:北京|上海|广州|深圳|杭州|远程)|不要全远程|not remote|不要求|不需要|无需|不限薪|不限制",
        text,
    ):
        raise Clarify("请明确保留的城市、工作方式或要删除的条件。")
    spec = public_spec(base) if base else {}
    must: dict[str, Any] = base.must.model_dump(exclude_unset=True) if base else {}
    prefer = [x.model_dump() for x in base.prefer] if base else []
    excluded = [x.model_dump() for x in base.exclude] if base else []
    parts = [p.strip() for p in re.split(r"[，,。；;！\n]", text) if p.strip()]
    cities = [
        v
        for k, v in CITIES.items()
        if k in text or re.search(r"\b" + v[3:].lower() + r"\b", text)
    ]
    work: list[dict[str, Any]] = []
    if cities:
        branch: dict[str, Any] = {"city_any": cities}
        if re.search("线下|现场|onsite|on-site", text):
            branch.update(remote=False, onsite_only=True)
        work.append(branch)
    if re.search(r"远程|\bremote\b", text):
        remote: dict[str, Any] = {"remote": True}
        if re.search(r"中国|大陆|\bchina\b", text):
            remote["country"] = "CN"
        if re.search("美国|us only", text):
            remote["country"] = "US"
        if m := re.search(r"utc\s*([+-]\d{1,2}(?:\.\d+)?)", text):
            remote["utc_offset"] = float(m[1])
        if cities and not re.search(r"或|\bor\b", text):
            raise Clarify("请确认城市与远程是任选关系，还是只要远程。")
        work.append(remote)
    if work:
        must["work_options_any"] = work
    yr = re.search(
        r"(?:我有|本人有|有|具备)?\s*(\d{1,2})\s*年\s*(后端|开发|架构)?(?:工作)?经验",
        text,
    )
    scope = {
        "后端": "backend",
        "开发": "development",
        "架构": "architecture",
        None: "general",
    }
    if requested := re.search(
        r"(?:要求|经验|年限)\s*(\d+)\s*[-–~至]\s*(\d+)\s*年", text
    ):
        must["experience"] = {
            "scope": "general",
            "min_months": int(requested[1]) * 12,
            "max_months": int(requested[2]) * 12,
        }
    elif yr:
        if re.search("要求|岗位年限", text):
            must["experience"] = {"scope": scope[yr[2]], "min_months": int(yr[1]) * 12}
        else:
            spec["candidate"] = {
                "check_declared_experience": True,
                "experience": [{"scope": scope[yr[2]], "months": int(yr[1]) * 12}],
            }
    if base and ("关闭年限" in text or "不核对年限" in text):
        spec["candidate"] = base.candidate.model_dump() | {
            "check_declared_experience": False
        }
    if re.search("全职|full[ -]?time", text):
        must["employment_any"] = ["full_time"]
    if re.search("兼职|part[ -]?time", text):
        must["employment_any"] = ["part_time"]
    if "英文沟通" in text:
        must["languages_all"] = ["en"]
    for tag, val in (
        ("外包用工", "outsourced"),
        ("劳务派遣", "dispatch"),
        ("外驻", "onsite_vendor"),
    ):
        if tag in text:
            if not re.search("不接受|排除|不要|拒绝", text):
                raise Clarify("请明确用工排除范围。")
            excluded.append({"field": "engagement", "value": val})
    roletext = re.sub(r"年\s*(后端|开发|架构)?(?:工作)?经验", "", text)
    roles = [k for k, words in ROLES.items() if any(w in roletext for w in words)]
    if roles:
        must["role_any"] = roles
    elif not base and cities:
        # Keep unfamiliar job names when a city is recognized.
        for chunk in parts:
            phrase = chunk
            for cn, code in CITIES.items():
                phrase = phrase.replace(cn, "").replace(code[3:].lower(), "")
            phrase = re.sub(
                r"^(?:我想找|想找|只看|找|的|在|或|\s)+", "", phrase
            ).strip()
            if not phrase or re.search(
                r"年|月|薪|工资|全职|兼职|远程|线下|现场|公司|人|优先|必须|排除|要求|拒绝|需要|至少|(?:不|最)好|不接受|utc",
                phrase,
            ):
                continue
            if any(
                re.search(r"(?<![a-z])" + re.escape(w) + r"(?![a-z])", phrase)
                for w in SKILLS
            ):
                continue
            if re.fullmatch(r"[\w +.#-]{2,70}", phrase) and phrase not in (
                "岗位",
                "工作",
                "职位",
            ):
                if not reviewed and not _job_title(phrase):
                    raise Clarify("请明确希望从事的职位，或使用组合筛选指定职位名。")
                must["role_any"] = [phrase]
                break
    req = []
    options = []
    for part in parts:
        soft = bool(re.search("优先|最好|加分|偏好|prefer", part))
        neg = bool(re.search("不要|排除|不接受|拒绝|exclude", part))
        if m := re.search(r"(\d{1,7})\s*人(?!民)", part):
            if neg or re.search("以下|少于|至多", part):
                raise Clarify("目前公司规模支持人数下限，请确认人数。")
            prefer = [x for x in prefer if x["field"] != "employee_count"]
            if soft:
                must.pop("employee_min", None)
                prefer.append(
                    {"field": "employee_count", "min": int(m[1]), "weight": 1}
                )
            else:
                must["employee_min"] = int(m[1])
        if pay := salary_term(part):
            prefer = [x for x in prefer if x["field"] != "salary"]
            if soft:
                must.pop("salary", None)
                prefer.append({"field": "salary", "value": pay, "weight": 1})
            else:
                must["salary"] = pay
        if re.search(r"(?:我会|本人会|我熟悉|^会\s*(?:python|java|go))", part):
            raise Clarify("请确认个人技能是否也要求岗位必须使用。")
        words = re.findall(
            r"(?<![a-z0-9])(?:" + "|".join(map(re.escape, SKILLS)) + r")(?![a-z0-9])",
            part,
        )
        if re.search(
            r"必须|要求|需要|至少|不要|不接受|排除|最好|优先|prefer|must|exclude", part
        ):
            unknown = [
                w
                for w in re.findall(r"[a-z][a-z0-9.+#-]*", part)
                if w not in SKILLS
                and w
                not in {
                    "must",
                    "use",
                    "or",
                    "and",
                    "prefer",
                    "exclude",
                    "usd",
                    "cny",
                    "eur",
                    "k",
                    "remote",
                    "china",
                    "full-time",
                    "time",
                    "full",
                }
                and not any(
                    w in a.split() for aliases in ROLES.values() for a in aliases
                )
            ]
            if words and re.search("必须|要求|需要|不要|不接受|排除", part):
                residual = part
                for word in words:
                    residual = residual.replace(word, "")
                residual = re.sub(
                    r"必须|需要|要求|掌握|具备|熟悉|会|用|使用|不要|排除|不接受|且|和|或|与|岗位|技术|技能|以及|并|\s+",
                    "",
                    residual,
                )
                if (
                    residual
                    and re.search(
                        r"认证|证书|资质|牌照|学历|学位|驾照|^[一-龥]{2,}$", residual
                    )
                    and not any(
                        w in residual for values in ROLES.values() for w in values
                    )
                ):
                    raise Clarify(f"请确认尚未识别的条件「{part}」。")
            if unknown or (
                not words
                and not re.search(
                    r"\d+\s*人|薪|工资|外包用工|劳务派遣|外驻|年|全职|兼职|远程|现场|线下|北京|上海|广州|深圳|杭州",
                    part,
                )
            ):
                raise Clarify(f"请确认尚未识别的条件「{part}」。")
        if re.search(r"年薪|月薪|月基本工资|时薪", part) and not pay:
            raise Clarify("请明确金额、币种、工资口径与周期。")
        if not words:
            continue
        if neg:
            excluded.extend({"field": "skill", "value": w} for w in words)
        elif soft:
            prefer.extend({"field": "skill", "value": w, "weight": 2} for w in words)
        else:
            for group in re.split(r"且|并且|\band\b", part):
                terms = [
                    w
                    for w in words
                    if re.search(
                        r"(?<![a-z0-9])" + re.escape(w) + r"(?![a-z0-9])", group
                    )
                ]
                if len(terms) > 1 and re.search(r"或|\bor\b", group):
                    options.append(terms)
                else:
                    req.extend(terms)
    if req:
        must["skills_all"] = list(dict.fromkeys(req))
    if options:
        must["skills_any"] = options
    if (
        not must
        and not base
        and not excluded
        and not prefer
        and re.fullmatch(r"[\w .+#-]{2,70}", text)
        and not re.search(r"\d+[k万]|必须|不要|最高|工资|排除|薪资|经验|外包", text)
        and (reviewed or _job_title(text))
    ):
        must["role_any"] = [raw.strip()]
    if not must:
        raise Clarify("请补充岗位、地点或技能等求职条件，也可以使用组合筛选。")
    if prefer or base:
        spec["prefer"] = prefer
    if excluded or base:
        spec["exclude"] = excluded
    spec["must"] = must
    updated = SearchSpec.model_validate(spec)
    if base and updated == base:
        raise Clarify("没有识别到变化，请单独指定要修改的条件。")
    return updated


def _job_title(text: str) -> bool:
    """Without a model verdict, an arbitrary string is not a job title."""
    if text.endswith("岗位") and re.search("找|推荐|想要|随便|什么|合适|求职", text):
        return False
    return bool(
        re.search(
            r"(?:师|员|经理|总监|主管|助理|顾问|医生|护士|前台|司机|主播|会计|"
            r"设计|开发|工程|测试|文案|编辑|美工|保安|客服|.+岗位|"
            r"\b(?:engineer|designer|developer|manager|analyst|assistant|qa|hr))$",
            text,
        )
    )
