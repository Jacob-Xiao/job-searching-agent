from datetime import date, timedelta
from typing import Any

from .contracts import parse
from .models import Posting


def judge(must: dict[str, Any], facts: dict[str, Any], **query: Any) -> str:
    from .matching import evaluate

    p = Posting(
        title="Software Engineer",
        company="甲",
        city="CN-Shanghai",
        remote=False,
        skills=["JavaScript", "Go", "SQL"],
        facts=facts,
    )
    return evaluate(p, parse({"spec": {"must": must, **query}})).state


PAY = {
    "salary": {
        "min": 25000,
        "currency": "CNY",
        "period": "month",
        "basis": "base",
        "compare": "floor",
    }
}


def test_t03_t04() -> None:
    from .facts import monthly

    for value, expected in zip(
        ["25–35K·14薪", "20-30K", "最高 24K", "面议"],
        ["matches", "uncertain", "exclude", "uncertain"],
        strict=True,
    ):
        pay = monthly(value)
        assert judge(PAY, {"variants": [{"salary": pay}]}) == expected
    others: list[dict[str, Any]] = [
        {"currency": "EUR", "period": "hour"},
        {"currency": "USD", "period": "year", "estimated": True},
        {"basis": "total"},
    ]
    for other in others:
        assert (
            judge(PAY, {"variants": [{"salary": monthly("30K") | other}]})
            == "uncertain"
        )


def test_t05() -> None:
    candidate = {
        "check_declared_experience": True,
        "experience": [{"scope": "development", "months": 36}],
    }
    req = {"scope": "development", "min_months": 36, "max_months": 60}
    assert (
        judge({"skills_all": ["SQL"]}, {"experience": [req]}, candidate=candidate)
        == "matches"
    )
    two = {"experience": [req, {"scope": "architecture", "min_months": 24}]}
    assert judge({"skills_all": ["SQL"]}, two, candidate=candidate) == "uncertain"
    candidate["check_declared_experience"] = False
    assert judge({"skills_all": ["SQL"]}, two, candidate=candidate) == "matches"
    for a, b, out in [(36, 60, "matches"), (48, 72, "uncertain"), (72, 96, "exclude")]:
        assert (
            judge(
                {"experience": req},
                {"experience": [req | {"min_months": a, "max_months": b}]},
            )
            == out
        )


def test_t06_t07() -> None:
    q = {"work_options_any": [{"remote": True, "country": "CN", "utc_offset": 8}]}
    for mode, countries, tz, out in [
        ("remote", ["US"], [8], "exclude"),
        ("hybrid", [], [], "exclude"),
        ("remote", [], [], "matches"),
        ("remote", None, [], "uncertain"),
        ("remote", ["CN"], [3], "exclude"),
    ]:
        assert (
            judge(
                q, {"variants": [{"mode": mode, "countries": countries, "offsets": tz}]}
            )
            == out
        )
    assert judge({"skills_all": ["Java"]}, {"skills_complete": True}) == "exclude"
    assert (
        judge({"skills_all": ["SQL"], "skills_any": [["Python", "Go"]]}, {})
        == "matches"
    )


def test_t08() -> None:
    now = date.today()
    fact = {
        "entity": "A",
        "low": 501,
        "high": 501,
        "as_of": now.isoformat(),
        "reference": "annual report",
        "trusted": True,
    }
    cases: list[tuple[dict[str, Any], str]] = [
        ({}, "matches"),
        ({"entity": "parent"}, "uncertain"),
        ({"low": 201, "high": 500}, "uncertain"),
        ({"as_of": (now - timedelta(days=570)).isoformat()}, "uncertain"),
        ({"low": 100, "high": 499}, "exclude"),
    ]
    for patch, state in cases:
        assert (
            judge({"employee_min": 500}, {"entity": "A", "profile": fact | patch})
            == state
        )
    assert (
        judge(
            {"skills_all": ["SQL"]},
            {},
            prefer=[{"field": "employee_count", "min": 500, "weight": 1}],
        )
        == "matches"
    )


def test_t09_no_cross_city() -> None:
    from .facts import monthly

    x = {
        "variants": [
            {"city": "CN-Beijing", "mode": "onsite", "salary": monthly("19K")},
            {"city": "CN-Shanghai", "mode": "onsite", "salary": monthly("35K")},
        ]
    }
    assert (
        judge(PAY | {"work_options_any": [{"city_any": ["CN-Beijing"]}]}, x)
        == "exclude"
    )
    assert (
        judge(PAY | {"work_options_any": [{"city_any": ["CN-Shanghai"]}]}, x)
        == "matches"
    )
