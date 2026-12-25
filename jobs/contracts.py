"""M3 structured search contract. Reject unsupported constraints."""

from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Token = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=70)
]
CITIES = {
    "杭州": "CN-Hangzhou",
    "北京": "CN-Beijing",
    "上海": "CN-Shanghai",
    "深圳": "CN-Shenzhen",
    "广州": "CN-Guangzhou",
}
ROLES = {
    "head_chef": (
        "主厨",
        "厨师长",
        "总厨",
        "chef de cuisine",
        "executive chef",
        "head chef",
    ),
    "data_analyst": ("数据分析师", "数据分析", "data analyst"),
    "backend_engineer": (
        "后端工程师",
        "后端开发",
        "backend engineer",
        "backend developer",
        "后端",
        "back-end engineer",
    ),
    "product_manager": ("产品经理", "product manager"),
    "sales": ("销售", "sales", "account executive"),
    "support": ("客户支持", "客服", "customer support", "customer service"),
    "software": (
        "软件工程师",
        "软件开发工程师",
        "software engineer",
        "software development engineer",
    ),
    "operations": ("运营", "operations"),
    "qa": ("质量工程师", "质量工程", "测试工程", "quality engineer", "qa engineer"),
    "supply_chain": ("供应链", "supply chain", "采购", "物流", "logistics"),
    "business_development": ("商务拓展", "业务拓展", "business development"),
}
SKILLS = (
    "excel",
    "python",
    "sql",
    "java",
    "go",
    "tableau",
    "sap",
    "javascript",
    "react",
    "fastapi",
    "django",
    "c++",
    "rust",
    "docker",
    "kubernetes",
    "spark",
    "node.js",
)


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


Months = Annotated[int, Field(ge=0, le=1200)]
Amount = Annotated[int, Field(gt=0, le=1_000_000_000)]


class Range(Strict):
    scope: Token
    min_months: Months
    max_months: Months | None = None

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if self.max_months is not None and self.max_months < self.min_months:
            raise ValueError("reversed range")
        return self


class Experience(Strict):
    scope: Token
    months: Months


class Candidate(Strict):
    check_declared_experience: bool = False
    experience: list[Experience] = Field(default_factory=list, max_length=10)

    @model_validator(mode="after")
    def unique_scope(self) -> Self:
        if len({a.scope for a in self.experience}) != len(self.experience):
            raise ValueError("duplicate scope")
        return self


class Floor(Strict):
    currency: Literal["CNY", "USD", "EUR"]
    period: Literal["month", "year", "hour"]
    basis: Literal["base", "total"]
    min: Amount
    compare: Literal["floor", "ceiling"] = "floor"


class Preference(Strict):
    field: Literal["employee_count"]
    min: Amount
    weight: int = Field(default=1, ge=1, le=10)


class SkillPreference(Strict):
    field: Literal["skill"]
    value: Token
    weight: int = Field(default=1, ge=1, le=10)


class SalaryPreference(Strict):
    field: Literal["salary"]
    value: Floor
    weight: int = Field(default=1, ge=1, le=10)


class Exclusion(Strict):
    field: Literal["engagement", "skill", "company"]
    value: Token

    @model_validator(mode="after")
    def meaningful(self) -> Self:
        if self.field == "engagement" and self.value not in (
            "outsourced",
            "dispatch",
            "onsite_vendor",
        ):
            raise ValueError("invalid engagement")
        return self


class Work(Strict):
    onsite_only: bool = False
    city_any: list[
        Literal[
            "CN-Shanghai", "CN-Hangzhou", "CN-Beijing", "CN-Shenzhen", "CN-Guangzhou"
        ]
    ] = Field(default_factory=list, max_length=3)
    remote: bool | None = None
    country: Token | None = Field(default=None, pattern="^[A-Z]{2}$")
    utc_offset: float | None = Field(default=None, ge=-12, le=14)

    @model_validator(mode="after")
    def has_option(self) -> Self:
        if self.onsite_only and self.remote is not False:
            raise ValueError("onsite only conflicts with remote")
        if (self.country or self.utc_offset is not None) and self.remote is not True:
            raise ValueError("remote eligibility must be explicit")
        if not self.city_any and self.remote is None:
            raise ValueError("missing work constraint")
        return self


class Must(Strict):
    employment_any: list[Literal["full_time", "part_time", "intern", "contract"]] = (
        Field(default_factory=list, max_length=4)
    )
    languages_all: list[Token] = Field(default_factory=list, max_length=6)
    employee_min: Amount | None = None
    salary: Floor | None = None
    experience: Range | None = None
    skills_any: list[Annotated[list[Token], Field(min_length=1, max_length=12)]] = (
        Field(default_factory=list, max_length=8)
    )
    role_any: list[Token] = Field(default_factory=list, max_length=8)
    work_options_any: list[Work] = Field(default_factory=list, max_length=5)
    skills_all: list[Token] = Field(default_factory=list, max_length=10)

    @model_validator(mode="after")
    def nonempty(self) -> Self:
        if not (
            self.employment_any
            or self.languages_all
            or self.role_any
            or self.work_options_any
            or self.skills_all
            or self.salary
            or self.experience
            or self.skills_any
            or self.employee_min
        ):
            raise ValueError("empty query")
        return self


class SearchSpec(Strict):
    schema_version: Literal[1] = 1
    revision: int = Field(default=1, ge=1)
    must: Must
    candidate: Candidate = Field(default_factory=Candidate)
    exclude: list[Exclusion] = Field(default_factory=list, max_length=12)
    prefer: list[Preference | SkillPreference | SalaryPreference] = Field(
        default_factory=list, max_length=8
    )
    unknown_policy: Literal["separate"] = "separate"
    sort: Literal["relevance", "published"] = "relevance"

    @model_validator(mode="after")
    def consistent(self) -> Self:
        blocked = {x.value.casefold() for x in self.exclude if x.field == "skill"}
        if any(s.casefold() in blocked for s in self.must.skills_all) or any(
            all(s.casefold() in blocked for s in g) for g in self.must.skills_any
        ):
            raise ValueError("contradictory requirement")
        return self

    @model_validator(mode="before")
    @classmethod
    def check_version(cls, v: object) -> object:
        if isinstance(v, dict) and any(
            type(v.get(k, 1)) is not int for k in ("revision", "schema_version")
        ):
            raise ValueError("invalid version")
        return v


class Input(Strict):
    text: (
        Annotated[
            str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)
        ]
        | None
    ) = None
    spec: SearchSpec | None = None

    @model_validator(mode="after")
    def exactly_one(self) -> Self:
        if (self.spec is None) == (self.text is None):
            raise ValueError("submit text or spec")
        return self


def parse(data: object, *, interactive: bool = False) -> SearchSpec:
    value = Input.model_validate(data)
    if value.spec:
        return value.spec
    from . import deepseek
    from .natural import understand

    text = value.text or ""
    if interactive and deepseek.limit() > 0:
        return understand(deepseek.review(text, aliases=True), reviewed=True)
    return understand(deepseek.normalize(text))


def public_spec(spec: SearchSpec) -> dict[str, object]:
    return spec.model_dump(exclude_unset=True, exclude_none=True) | {
        "schema_version": 1,
        "revision": spec.revision,
        "unknown_policy": "separate",
        "sort": spec.sort,
    }
