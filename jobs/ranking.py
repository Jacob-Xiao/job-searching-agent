from datetime import datetime
from typing import Any

from .contracts import ROLES, SearchSpec
from .matching import PASS, Verdict
from .models import Posting

VERSION = "m3.1"


def rank(
    row: Posting, outcome: Verdict, spec: SearchSpec | None, at: datetime
) -> dict[str, Any]:
    raw = row.facts.get("posted_at")
    when = datetime.fromisoformat(raw) if raw else None
    if when and when > at:
        when = None
    freshness = 2 ** (-(at - when).total_seconds() / (14 * 86400)) if when else 0.0
    checks = outcome.checks
    evidence = sum(x != 1 for x in checks.values()) / len(checks) if checks else 0.0
    weights: dict[str, tuple[int, float]] = {
        "新鲜度": (10, freshness),
        "证据": (5, evidence),
    }
    if spec:
        if spec.must.role_any:
            exact = any(
                ROLES.get(role, (role,))[0].casefold() in row.title.casefold()
                for role in spec.must.role_any
            )
            weights["职位"] = (40, 1.0 if exact else 0.85)
        skills = [v for k, v in checks.items() if k.startswith("技能 ")]
        if skills:
            weights["技能"] = (25, skills.count(PASS) / len(skills))
        if spec.prefer:
            weights["偏好"] = (
                20,
                outcome.preference / sum(x.weight for x in spec.prefer),
            )
    score = (
        100
        * sum(w * x for w, x in weights.values())
        / sum(w for w, _ in weights.values())
    )
    return {
        "score": round(score, 3),
        "components": {k: round(x, 4) for k, (_, x) in weights.items()},
        "published": raw if when else None,
        "checks": {k: ("排除", "需确认", "满足")[x] for k, x in checks.items()},
    }


def sort_key(
    row: Posting, ranking: dict[str, Any], spec: SearchSpec | None
) -> tuple[float, float, str]:
    if spec and spec.sort == "published":
        value = (
            datetime.fromisoformat(ranking["published"]).timestamp()
            if ranking["published"]
            else float("-inf")
        )
    else:
        value = ranking["score"]
    return (-value, -row.checked_at.timestamp(), str(row.job_id or row.pk))
