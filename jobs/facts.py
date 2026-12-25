"""Validated, source-owned facts. A posting and all of its evidence expire together."""

import re
from datetime import date
from typing import Any, Literal, Self

from pydantic import Field, model_validator

from .contracts import Amount, Range, Strict, Token

PARSER = "m2.1"


class Pay(Strict):
    currency: Token
    period: Token
    basis: Literal["base", "total", "unknown"] = "unknown"
    low: Amount | None = None
    high: Amount | None = None
    estimated: bool = False
    payments: int | None = Field(default=None, ge=1, le=36)
    unit: Token | None = None

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if self.low and self.high and self.low > self.high:
            raise ValueError("reversed salary")
        return self


class Variant(Strict):
    city: str = Field(default="", max_length=70)
    mode: Literal["onsite", "remote", "hybrid", "unknown"] = "unknown"
    countries: list[Token] | None = None
    partial_countries: bool = False
    offsets: list[float] | None = None
    salary: Pay | None = None
    path: Token = "variants"


class Headcount(Strict):
    entity: Token
    low: Amount
    high: Amount | None = None
    as_of: str
    reference: Token
    trusted: bool = False

    @model_validator(mode="after")
    def ordered(self) -> Self:
        date.fromisoformat(self.as_of)
        if self.high and self.high < self.low:
            raise ValueError("reversed size")
        return self


class Facts(Strict):
    posted_at: str | None = None
    employment: Literal["full_time", "part_time", "intern", "contract"] | None = None
    engagement: Literal["direct", "outsourced", "dispatch", "onsite_vendor"] | None = (
        None
    )
    languages: list[Token] = Field(default_factory=list)

    @model_validator(mode="after")
    def posted(self) -> Self:
        from datetime import datetime

        if self.posted_at and not datetime.fromisoformat(self.posted_at).tzinfo:
            raise ValueError("publication time must have an offset")
        return self

    entity: Token | None = None
    requisition: Token | None = None
    department: Token | None = None
    profile: Headcount | None = None
    variants: list[Variant] = Field(default_factory=list, max_length=50)
    experience: list[Range] = Field(default_factory=list, max_length=24)
    skills_complete: bool = False
    paths: dict[str, str] = Field(default_factory=dict)
    parser: str = PARSER


def monthly(value: str) -> dict[str, Any]:
    """Use only for a source explicitly declaring CNY monthly base pay."""
    value = value.replace(" ", "").upper()
    match = re.fullmatch(
        r"(最高|最低)?(\d{1,5}(?:\.\d{1,2})?)(K)?(?:[~至–—-](\d{1,5}(?:\.\d{1,2})?)(K)?)?(?:元)?(?:/月)?(?:[·×](\d{1,2})薪)?",
        value,
    )
    if not match:
        return {"currency": "CNY", "period": "month", "basis": "base"}
    sign, lo, a, hi, b, n = match.groups()
    factor = 1000 if a or b else 1
    pay = Pay(
        currency="CNY",
        period="month",
        basis="base",
        low=None if sign == "最高" else round(float(lo) * factor),
        high=None if sign == "最低" else round(float(hi or lo) * factor),
        payments=int(n) if n else None,
        unit=value,
    )
    return pay.model_dump(exclude_none=True)


def format_pay(pay: Pay | None) -> str:
    if not pay or not (pay.low or pay.high):
        return "暂无已核实的薪资下限"
    amount = (
        f"{pay.low:,}–{pay.high:,}"
        if pay.low and pay.high and pay.low != pay.high
        else f"最高 {pay.high:,}"
        if not pay.low
        else f"最低 {pay.low:,}"
        if not pay.high
        else f"{pay.low:,}"
    )
    period = {"month": "月", "year": "年", "hour": "小时"}.get(pay.period, pay.period)
    basis = {"base": "基本工资", "total": "总包", "unknown": "口径待确认"}[pay.basis]
    return (
        f"{pay.currency} {amount}/{period}"
        + (f" · {pay.payments}薪" if pay.payments else "")
        + " · "
        + basis
        + (" · 估算" if pay.estimated else "")
    )
