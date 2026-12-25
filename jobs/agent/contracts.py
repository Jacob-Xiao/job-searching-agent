"""Validated tool inputs. The planner never supplies arbitrary browser code or URLs."""

from copy import deepcopy
from typing import Annotated, Any, Literal

from pydantic import Field, StringConstraints, field_validator, model_validator

from ..contracts import ROLES, SearchSpec, Strict

Short = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)
]


class Requirement(Strict):
    text: Short
    priority: Literal["required", "preferred", "exclude"]
    check: Literal["structured", "browser", "user"]


class Plan(Strict):
    spec: SearchSpec | None
    requirements: list[Requirement] = Field(max_length=24)
    profile: list[Short] = Field(max_length=8)
    research: list[Short] = Field(max_length=8)
    questions: list[Short] = Field(max_length=3)

    @model_validator(mode="before")
    @classmethod
    def unpack_plan(cls, raw: Any) -> Any:
        # Some tool calls nest the entire plan in spec. Lift only unambiguous
        # sibling fields; strict validation still rejects unknown or duplicate keys.
        if not isinstance(raw, dict) or not isinstance(raw.get("spec"), dict):
            return raw
        data = deepcopy(raw)
        for field in ("requirements", "profile", "research", "questions"):
            if field not in data and field in data["spec"]:
                data[field] = data["spec"].pop(field)
        return data

    @field_validator("spec", mode="before")
    @classmethod
    def canonical_spec(cls, raw: Any) -> Any:
        if not isinstance(raw, dict) or not isinstance(raw.get("must"), dict):
            return raw
        spec = deepcopy(raw)
        must = spec["must"]
        roles = must.get("role_any")
        if isinstance(roles, list) and all(isinstance(role, str) for role in roles):
            aliases = {
                word.casefold(): key for key, words in ROLES.items() for word in words
            }
            must["role_any"] = list(
                dict.fromkeys(aliases.get(role.casefold(), role) for role in roles)
            )
        # CN is redundant for the five CN city codes. Never discard a conflicting
        # country or a real remote eligibility requirement.
        work = must.get("work_options_any")
        if isinstance(work, list):
            for branch in work:
                if (
                    isinstance(branch, dict)
                    and branch.get("city_any")
                    and branch.get("remote") is not True
                    and branch.get("country") == "CN"
                ):
                    del branch["country"]
        return spec


class Question(Strict):
    question: str = Field(min_length=2, max_length=240)


class Discovery(Strict):
    query: Short


class Link(Strict):
    ref: int = Field(gt=0)


class Interaction(Strict):
    action: Literal["fill", "select", "click", "scroll", "wait", "back"]
    element: int = Field(default=0, ge=0, le=40)
    value: str = Field(default="", max_length=48)


class Empty(Strict):
    pass


class Finish(Strict):
    picks: list[Annotated[int, Field(gt=0, le=2**63 - 1)]] = Field(
        default_factory=list, max_length=10
    )


TOOLS: dict[str, tuple[type[Strict], str]] = {
    "update_requirements": (
        Plan,
        "从输入拆解完整需求，保留已有约束。spec 只包含能表达的条件，缺少目标时设为 null。",
    ),
    "ask_user": (
        Question,
        "询问只有本人能决定的关键要求并暂停。不要索要身份、联系方式或详细地址。",
    ),
    "search_local": (Empty, "按当前条件查许可范围内的本地库，匹配、分组并排序。"),
    "search_web": (Empty, "复用原有八站工作流进行标题搜索和详情核验。"),
    "list_sources": (Empty, "列出已知招聘平台和可用的候选引用。"),
    "discover_sources": (
        Discovery,
        "用公开岗位关键词查找新的招聘网站或企业招聘入口，避免个人背景。",
    ),
    "browser_open": (Link, "在隔离浏览器打开本任务中已发现的招聘链接编号。"),
    "browser_snapshot": (Empty, "观察当前页面的岗位信息、链接与搜索控件。"),
    "browser_interact": (
        Interaction,
        "按页面元素编号搜索、选择、展开，或滚动、等待、后退。打开链接请用 browser_open。",
    ),
    "extract_jobs": (Empty, "从当前页提取岗位链接和事实片段，保存为待核实的公开线索。"),
    "verify_job": (Link, "用原站核验器检查已知平台上某个岗位链接的标题与地点。"),
    "evaluate_jobs": (Empty, "重新按现有硬性条件核对本地岗位，统计冲突。"),
    "rank_jobs": (Empty, "重新按现有评分规则排序本地候选。"),
    "get_search_stats": (Empty, "查看当前各渠道结果和证据缺口。"),
    "finish_task": (
        Finish,
        "证据已足够或无法再获得有效信息时结束。可在 picks 中按相关性提供已提取公开片段的链接编号，未核实项仍标记为线索。",
    ),
}
