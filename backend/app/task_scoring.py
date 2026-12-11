"""Configuration and tier selection for ordinary child tasks.

New task configuration only supports fixed points and manually selected tiers.
The database may still contain the old ``timed`` shape, so reads normalize that
shape in memory without writing it back or changing submission snapshots.
"""

from collections.abc import Mapping
from typing import Any

from pydantic import TypeAdapter, ValidationError

from .schemas import FixedScoring, ManualScoring, TaskScoring

SCORING_ADAPTER = TypeAdapter(TaskScoring)
WEEKDAYS = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")


def _legacy_tier_label(tier: Mapping[str, Any]) -> str | None:
    deadline = tier.get("deadline")
    if not isinstance(deadline, str) or not deadline:
        return None
    weekday = tier.get("weekday")
    prefix = (
        WEEKDAYS[weekday - 1] + " "
        if isinstance(weekday, int) and not isinstance(weekday, bool) and 1 <= weekday <= 7
        else ""
    )
    return f"{prefix}{deadline} 前"


def _legacy_timed_to_manual(value: Mapping[str, Any]) -> dict[str, object] | None:
    raw_tiers = value.get("tiers")
    if not isinstance(raw_tiers, list):
        return None
    tiers: list[dict[str, object]] = []
    names: set[str] = set()
    for raw_tier in raw_tiers:
        if not isinstance(raw_tier, Mapping):
            continue
        label = _legacy_tier_label(raw_tier)
        points = raw_tier.get("points")
        if label is None or not isinstance(points, int) or isinstance(points, bool):
            continue
        if not 0 <= points <= 1000:
            continue
        if label in names:
            label = f"{label}（第{len(tiers) + 1}档）"
        names.add(label)
        tiers.append({"name": label, "points": points})
    return {"mode": "manual", "tiers": tiers} if tiers else None


def read_scoring(value: object) -> TaskScoring:
    """Parse current scoring or normalize an old timed JSON value for reads.

    This function deliberately returns a new Pydantic value and never mutates
    the JSON stored on a task. Invalid legacy data falls back to fixed scoring
    so one malformed historical row cannot break task list responses.
    """

    try:
        return SCORING_ADAPTER.validate_python(value)
    except ValidationError:
        if isinstance(value, Mapping) and value.get("mode") == "timed":
            converted = _legacy_timed_to_manual(value)
            if converted is not None:
                try:
                    return SCORING_ADAPTER.validate_python(converted)
                except ValidationError:
                    pass
        return FixedScoring()


def validate_scoring(task_type: str, scoring: TaskScoring) -> None:
    """Validate rules shared by task create/update requests."""

    del task_type  # Kept in the service API for callers that validate by task type.
    if isinstance(scoring, ManualScoring) and len({tier.name for tier in scoring.tiers}) != len(scoring.tiers):
        raise ValueError("手动档位名称不能重复")


def select_tier(scoring: TaskScoring, tier_name: str | None):
    """Select a manually named tier; fixed tasks use their task points."""

    if isinstance(scoring, ManualScoring):
        for tier in scoring.tiers:
            if tier.name == tier_name:
                return tier
        raise ValueError("请选择一个有效的积分档位")
    if tier_name is not None:
        raise ValueError("该任务不能手动选档")
    return None
