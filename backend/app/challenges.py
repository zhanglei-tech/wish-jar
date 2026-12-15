import re
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from .constants import SUBMISSION_APPROVED
from .models import ParentTaskSubmission, Submission


Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Number = Annotated[Decimal, Field(max_digits=12, decimal_places=6, allow_inf_nan=False)]


class Bound(BaseModel):
    value: Number
    inclusive: bool = True


class ChallengeOption(BaseModel):
    label: Label
    qualifies: bool = False


class ChallengeConfig(BaseModel):
    days: int = Field(default=14, ge=1, le=365)
    input: Literal['confirm', 'choice', 'number'] = 'confirm'
    rule: Literal['record', 'qualify'] = 'record'
    options: list[ChallengeOption] = Field(default_factory=list, max_length=20)
    unit: Annotated[str, StringConstraints(strip_whitespace=True, max_length=20)] = ''
    lower: Bound | None = None
    upper: Bound | None = None

    @model_validator(mode='after')
    def validate_rule(self):
        if self.input == 'choice':
            if not self.options or len({option.label for option in self.options}) != len(self.options):
                raise ValueError('请填写至少一个选项，且选项名称不能重复')
            if self.rule == 'qualify' and not any(option.qualifies for option in self.options):
                raise ValueError('请至少选择一个达标选项')
        elif self.options:
            raise ValueError('仅单选打卡可以设置选项')
        if self.input == 'number' and self.rule == 'qualify':
            if self.lower is None and self.upper is None:
                raise ValueError('请设置数值下限或上限')
            if self.lower and self.upper and (
                self.lower.value > self.upper.value or (
                    self.lower.value == self.upper.value and not (self.lower.inclusive and self.upper.inclusive)
                )
            ):
                raise ValueError('数值区间内至少需要有一个可达标的数值')
        elif self.lower or self.upper:
            raise ValueError('仅数值达标可以设置上下限')
        if self.input == 'confirm' and self.rule != 'record':
            raise ValueError('完成确认按连续记录计数')
        return self


class ChallengeEntry(BaseModel):
    value: str | None = None
    qualifies: bool


class ChallengeProgress(BaseModel):
    days: int
    target: int
    completed: bool


def make_entry(config: ChallengeConfig | None, raw: str | None) -> dict | None:
    if config is None:
        if raw is not None:
            raise ValueError('该任务不需要填写挑战记录')
        return None
    if config.input == 'confirm':
        if raw is not None:
            raise ValueError('该挑战只需确认完成')
        return {'value': None, 'qualifies': True}
    if raw is None or not raw.strip():
        raise ValueError('请填写打卡值' if config.input == 'number' else '请选择打卡结果')
    raw = raw.strip()
    if config.input == 'choice':
        for option in config.options:
            if option.label == raw:
                return {'value': raw, 'qualifies': config.rule == 'record' or option.qualifies}
        raise ValueError('请选择任务配置中的选项')

    # Parse the submitted decimal directly so inclusivity matches the displayed threshold.
    try:
        if len(raw) > 32 or not re.fullmatch(r"-?(?:[0-9]+(?:\.[0-9]{0,6})?|\.[0-9]{1,6})", raw):
            raise ValueError
        value = Decimal(raw)
        if abs(value) >= 10**6:
            raise ValueError
    except (InvalidOperation, ValueError) as exc:
        raise ValueError('请输入有效数值，最多保留 6 位小数，绝对值小于 1000000') from exc
    lower, upper = config.lower, config.upper
    meets_lower = lower is None or value > lower.value or (lower.inclusive and value == lower.value)
    meets_upper = upper is None or value < upper.value or (upper.inclusive and value == upper.value)
    return {'value': format(value, 'f'), 'qualifies': meets_lower and meets_upper}


def _completed(db: Session, model, task_id: int) -> bool:
    points = model.points_awarded if model is Submission else model.points
    return db.scalar(select(model.id).where(model.task_id == task_id, points > 0).limit(1)) is not None


def is_completed(db: Session, task_id: int, *, parent: bool = False) -> bool:
    return _completed(db, ParentTaskSubmission if parent else Submission, task_id)


def _records(db: Session, model, task_id: int, start: date, end: date) -> dict[date, bool]:
    stmt = select(model.period_key, model.challenge_entry).where(
        model.task_id == task_id, model.period_key.between(start.isoformat(), end.isoformat()),
    )
    if model is Submission:
        stmt = stmt.where(model.status == SUBMISSION_APPROVED)
    else:
        stmt = stmt.where(model.confirmed_at.is_not(None))
    return {date.fromisoformat(key): entry['qualifies'] for key, entry in db.execute(stmt) if entry is not None}


def _count(records: dict[date, bool], start: date, step: int) -> int:
    count = 0
    while records.get(start, False):
        count += 1
        start += timedelta(days=step)
    return count


def challenge_progress(db: Session, task_id: int, target: int, today: date, *, parent: bool = False) -> ChallengeProgress:
    model = ParentTaskSubmission if parent else Submission
    done = _completed(db, model, task_id)
    if done:
        return ChallengeProgress(days=target, target=target, completed=True)
    records = _records(db, model, task_id, today - timedelta(days=target), today)
    cursor = today if today in records else today - timedelta(days=1)
    return ChallengeProgress(days=_count(records, cursor, -1), target=target, completed=False)


def challenge_can_award(db: Session, task_id: int, target: int, day: date, *, parent: bool = False) -> bool:
    model = ParentTaskSubmission if parent else Submission
    if _completed(db, model, task_id):
        return False
    span = timedelta(days=target - 1)
    records = _records(db, model, task_id, day - span, day if parent else day + span)
    return records.get(day, False) and (
        _count(records, day, -1) + _count(records, day + timedelta(days=1), 1) >= target
    )
