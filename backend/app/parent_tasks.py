from datetime import datetime

from sqlalchemy import and_, func, select, update
from sqlalchemy.orm import Session

from .challenges import ChallengeConfig, challenge_can_award, challenge_progress, is_completed, make_entry
from .config import Settings
from .constants import (
    PARENT_TASK_CREDIT,
    PARENT_TASK_DEPOSIT_REF,
    PARENT_TASK_SUBMISSION_REF,
    ROLE_CHILD,
    ROLE_PARENT,
    TASK_DAILY,
)
from .models import Member, ParentTask, ParentTaskReminder, ParentTaskSubmission, PointTransaction
from .schemas import (
    ParentTaskCard,
    ParentTaskCreate,
    ParentTaskDepositBalance,
    ParentTaskDepositCreate,
    ParentTaskOut,
    ParentTaskSubmissionCreate,
    ParentTaskSubmissionOut,
    ParentTaskUpdate,
)
from .services import _create_transaction, parse_weekdays, soft_delete_task, weekdays_to_string
from .timeutils import as_utc, period_key, to_local, utcnow


class ParentTaskError(ValueError):
    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code


def begin_write(db: Session, actor: Member) -> None:
    # In sqlite3's legacy transaction mode, the auth SELECT has not begun a write transaction.
    connection = db.connection()
    if connection.dialect.name == "sqlite":
        connection.exec_driver_sql("BEGIN IMMEDIATE")
    db.refresh(actor)
    if not actor.is_active:
        raise ParentTaskError(401, "登录状态无效")


def _member(db: Session, member_id: int, family_id: int, role: str) -> Member | None:
    member = db.get(Member, member_id)
    return member if member and member.family_id == family_id and member.role == role else None


def serialize_task(db: Session, task: ParentTask, *, show_challenge: bool = True) -> ParentTaskOut:
    parent = _member(db, task.assigned_parent_id, task.family_id, ROLE_PARENT)
    child = _member(db, task.child_id, task.family_id, ROLE_CHILD)
    return ParentTaskOut(
        id=task.id, child_id=task.child_id, assigned_parent_id=task.assigned_parent_id,
        title=task.title, description=task.description, points=task.points,
        task_type=task.task_type, active_weekdays=parse_weekdays(task.active_weekdays),
        active=task.active, child_name=child.name if child else "",
        assigned_parent_name=parent.name if parent else "",
        challenge=task.challenge if show_challenge else None,
    )


def serialize_submission(
    db: Session, row: ParentTaskSubmission, family_id: int, *, show_entry: bool = False,
) -> ParentTaskSubmissionOut:
    parent = _member(db, row.assigned_parent_id, family_id, ROLE_PARENT)
    return ParentTaskSubmissionOut(
        id=row.id, task_id=row.task_id, task_title=row.task_title, child_id=row.child_id,
        assigned_parent_id=row.assigned_parent_id, assigned_parent_name=parent.name if parent else "",
        points=row.points, note=row.note, period_key=row.period_key,
        submitted_at=as_utc(row.submitted_at), confirmed_at=as_utc(row.confirmed_at),
        challenge_entry=row.challenge_entry if show_entry else None,
    )


def list_tasks(db: Session, family_id: int, child_id: int | None) -> list[ParentTaskOut]:
    query = select(ParentTask).where(
        ParentTask.family_id == family_id, ParentTask.deleted_at.is_(None),
    )
    if child_id is not None:
        if not _member(db, child_id, family_id, ROLE_CHILD):
            raise ParentTaskError(404, "孩子不存在")
        query = query.where(ParentTask.child_id == child_id)
    return [serialize_task(db, task) for task in db.scalars(query.order_by(ParentTask.id.desc()))]


def _get_task(
    db: Session, task_id: int, family_id: int, *, include_deleted: bool = False,
) -> ParentTask:
    task = db.get(ParentTask, task_id)
    if not task or task.family_id != family_id:
        raise ParentTaskError(404, "家长任务不存在")
    if task.deleted_at is not None and not include_deleted:
        raise ParentTaskError(404, "家长任务不存在")
    return task


def delete_task(db: Session, parent: Member, task_id: int) -> None:
    task = _get_task(db, task_id, parent.family_id, include_deleted=True)
    soft_delete_task(task)


def create_task(db: Session, parent: Member, payload: ParentTaskCreate) -> ParentTaskOut:
    child = _member(db, payload.child_id, parent.family_id, ROLE_CHILD)
    assignee = _member(db, payload.assigned_parent_id, parent.family_id, ROLE_PARENT)
    if not child or not child.is_active:
        raise ParentTaskError(400, "请选择同家庭启用的孩子")
    if not assignee or not assignee.is_active:
        raise ParentTaskError(400, "请选择同家庭启用的家长")
    if payload.challenge is not None and (
        payload.task_type != TASK_DAILY or set(payload.active_weekdays) != set(range(1, 8)) or payload.points < 1
    ):
        raise ParentTaskError(400, "连续挑战须每天开放并设置固定奖励积分")
    task = ParentTask(**payload.model_dump(mode="json", exclude={"active_weekdays"}),
                      family_id=parent.family_id,
                      active_weekdays=weekdays_to_string(payload.active_weekdays))
    db.add(task)
    db.flush()
    return serialize_task(db, task)


def update_task(db: Session, parent: Member, task_id: int, payload: ParentTaskUpdate) -> ParentTaskOut:
    task = _get_task(db, task_id, parent.family_id)
    data = payload.model_dump(exclude_none=True)
    if payload.active_weekdays is not None:
        data["active_weekdays"] = weekdays_to_string(payload.active_weekdays)
    if task.challenge is not None and any(
        field in data and data[field] != getattr(task, field) for field in ("points", "active_weekdays")
    ):
        raise ParentTaskError(400, "挑战规则创建后固定，如需调整请新建挑战")
    for key, value in data.items():
        setattr(task, key, value)
    return serialize_task(db, task)


def _applies(task: ParentTask, settings: Settings, now: datetime) -> bool:
    return task.task_type != TASK_DAILY or to_local(now, settings).isoweekday() in parse_weekdays(task.active_weekdays)


def _active_members(db: Session, task: ParentTask) -> bool:
    parent = _member(db, task.assigned_parent_id, task.family_id, ROLE_PARENT)
    child = _member(db, task.child_id, task.family_id, ROLE_CHILD)
    return bool(parent and parent.is_active and child and child.is_active)


def _open_period(
    db: Session, task: ParentTask, settings: Settings, now: datetime, *, correcting: bool = False,
) -> tuple[str, ParentTaskSubmission | None]:
    if task.deleted_at is not None or not task.active or not _active_members(db, task):
        raise ParentTaskError(409, "该家长任务不可用")
    if not _applies(task, settings, now):
        raise ParentTaskError(409, "今天不是这个任务的适用日")
    key = period_key(task.task_type, settings, now)
    if task.challenge is not None and is_completed(db, task.id, parent=True):
        raise ParentTaskError(409, "连续挑战已完成")
    existing = db.scalar(select(ParentTaskSubmission).where(
        ParentTaskSubmission.task_id == task.id, ParentTaskSubmission.period_key == key,
    ))
    if correcting and existing is None:
        raise ParentTaskError(409, "今天还没有打卡")
    if not correcting and existing is not None:
        raise ParentTaskError(409, "该任务本周期已打卡")
    return key, existing


def submit(
    db: Session, parent: Member, task_id: int, payload: ParentTaskSubmissionCreate, settings: Settings,
) -> ParentTaskSubmissionOut:
    task = _get_task(db, task_id, parent.family_id)
    if task.assigned_parent_id != parent.id:
        raise ParentTaskError(403, "只有执行家长可以打卡")
    now = utcnow()
    config = ChallengeConfig.model_validate(task.challenge) if task.challenge is not None else None
    correcting = payload.challenge_version is not None
    if correcting and (config is None or config.input != "number"):
        raise ParentTaskError(400, "只有当天的数值挑战打卡可以更正")
    key, row = _open_period(db, task, settings, now, correcting=correcting)
    try:
        entry = make_entry(config, payload.challenge_value)
    except ValueError as exc:
        raise ParentTaskError(400, str(exc)) from exc
    if correcting and row is not None and as_utc(row.submitted_at) != as_utc(payload.challenge_version):
        raise ParentTaskError(409, "只能更正当天的最新记录，请刷新后再试")
    if row is None:
        row = ParentTaskSubmission(
            task_id=task.id, child_id=task.child_id, assigned_parent_id=parent.id,
            task_title=task.title, points=task.points if config is None else 0,
            period_key=key, submitted_at=now, confirmed_at=now,
        )
        db.add(row)
    if correcting:
        row.submitted_at = now
    row.note = payload.note.strip()
    row.challenge_entry = entry
    db.flush()
    if config is not None and challenge_can_award(db, task.id, config.days, to_local(now, settings).date(), parent=True):
        row.points = task.points
    return serialize_submission(db, row, parent.family_id, show_entry=True)


def remind(db: Session, child: Member, task_id: int, settings: Settings) -> None:
    task = _get_task(db, task_id, child.family_id)
    if task.child_id != child.id:
        raise ParentTaskError(403, "只有受益孩子可以提醒")
    now = utcnow()
    key, _ = _open_period(db, task, settings, now)
    existing = db.scalar(select(ParentTaskReminder.id).where(
        ParentTaskReminder.task_id == task.id, ParentTaskReminder.period_key == key,
    ))
    if existing is None:
        db.add(ParentTaskReminder(task_id=task.id, period_key=key, created_at=now))


def confirm(db: Session, child: Member, submission_id: int) -> ParentTaskSubmissionOut:
    row = db.get(ParentTaskSubmission, submission_id)
    if row is None:
        raise ParentTaskError(404, "打卡不存在")
    _get_task(db, row.task_id, child.family_id, include_deleted=True)
    if row.child_id != child.id:
        raise ParentTaskError(403, "只有受益孩子可以确认")
    now = utcnow()
    result = db.execute(update(ParentTaskSubmission).where(
        ParentTaskSubmission.id == row.id, ParentTaskSubmission.child_id == child.id,
        ParentTaskSubmission.confirmed_at.is_(None),
    ).values(confirmed_at=now, confirmed_by_id=child.id))
    if result.rowcount != 1:
        raise ParentTaskError(409, "这条打卡已确认")
    return serialize_submission(db, row, child.family_id)


def _deposit_balances(
    db: Session, parent: Member, child_id: int | None = None
) -> list[ParentTaskDepositBalance]:
    confirmed = (
        select(
            ParentTaskSubmission.child_id,
            func.sum(ParentTaskSubmission.points - func.coalesce(PointTransaction.delta, 0)).label("uncredited"),
        )
        .join(ParentTask, ParentTask.id == ParentTaskSubmission.task_id)
        .outerjoin(PointTransaction, and_(
            PointTransaction.family_id == ParentTask.family_id,
            PointTransaction.child_id == ParentTaskSubmission.child_id,
            PointTransaction.kind == PARENT_TASK_CREDIT,
            PointTransaction.ref_type == PARENT_TASK_SUBMISSION_REF,
            PointTransaction.ref_id == ParentTaskSubmission.id,
        ))
        .where(
            ParentTask.family_id == parent.family_id,
            ParentTaskSubmission.assigned_parent_id == parent.id,
            ParentTaskSubmission.confirmed_at.is_not(None),
        )
        .group_by(ParentTaskSubmission.child_id)
        .subquery()
    )
    deposits = (
        select(
            PointTransaction.child_id,
            func.sum(PointTransaction.delta).label("deposited"),
            func.max(PointTransaction.id).label("last_deposit_id"),
        )
        .where(
            PointTransaction.family_id == parent.family_id,
            PointTransaction.kind == PARENT_TASK_CREDIT,
            PointTransaction.ref_type == PARENT_TASK_DEPOSIT_REF,
            PointTransaction.ref_id == parent.id,
        )
        .group_by(PointTransaction.child_id)
        .subquery()
    )
    remaining = confirmed.c.uncredited - func.coalesce(deposits.c.deposited, 0)
    query = (
        select(Member.id, Member.name, remaining, deposits.c.last_deposit_id)
        .join(confirmed, confirmed.c.child_id == Member.id)
        .outerjoin(deposits, deposits.c.child_id == Member.id)
        .where(Member.family_id == parent.family_id, Member.role == ROLE_CHILD, Member.is_active.is_(True))
        .order_by(Member.id)
    )
    if child_id is None:
        query = query.where(remaining > 0)
    else:
        query = query.where(Member.id == child_id)
    return [
        ParentTaskDepositBalance(
            child_id=member_id, child_name=name, available_points=points, last_deposit_id=last_deposit_id,
        )
        for member_id, name, points, last_deposit_id in db.execute(query)
    ]


def deposit_balances(db: Session, parent: Member) -> list[ParentTaskDepositBalance]:
    return _deposit_balances(db, parent)


def deposit_points(
    db: Session, parent: Member, child_id: int, payload: ParentTaskDepositCreate
) -> ParentTaskDepositBalance:
    child = _member(db, child_id, parent.family_id, ROLE_CHILD)
    if not child:
        raise ParentTaskError(404, "孩子不存在")
    if not child.is_active:
        raise ParentTaskError(409, "孩子账号尚未启用")
    balances = _deposit_balances(db, parent, child.id)
    balance = balances[0] if balances else None
    if balance is None or balance.last_deposit_id != payload.last_deposit_id:
        raise ParentTaskError(409, "可存入积分已更新，请查看后重新提交")
    if payload.amount > balance.available_points:
        raise ParentTaskError(409, "存入金额超过可存入积分")
    transaction = _create_transaction(
        db, parent.family_id, child.id, payload.amount, PARENT_TASK_CREDIT, "家长存入任务积分",
        ref_type=PARENT_TASK_DEPOSIT_REF, ref_id=parent.id,
    )
    db.flush()
    balance.available_points -= payload.amount
    balance.last_deposit_id = transaction.id
    return balance


def current_cards(db: Session, actor: Member, settings: Settings) -> list[ParentTaskCard]:
    is_parent = actor.role == ROLE_PARENT
    owner = ParentTask.assigned_parent_id if is_parent else ParentTask.child_id
    tasks = db.scalars(select(ParentTask).where(
        ParentTask.family_id == actor.family_id, ParentTask.active.is_(True),
        ParentTask.deleted_at.is_(None), owner == actor.id,
    ).order_by(ParentTask.id)).all()
    now = utcnow()
    cards = []
    for task in tasks:
        if not _applies(task, settings, now) or not _active_members(db, task):
            continue
        key = period_key(task.task_type, settings, now)
        submission = db.scalar(select(ParentTaskSubmission).where(
            ParentTaskSubmission.task_id == task.id, ParentTaskSubmission.period_key == key,
        ))
        if submission and submission.confirmed_at and key == "once":
            continue
        progress = (
            challenge_progress(db, task.id, task.challenge["days"], to_local(now, settings).date(), parent=True)
            if task.challenge is not None else None
        )
        completed = progress is not None and progress.completed
        reminded = not completed and submission is None and db.scalar(select(ParentTaskReminder.id).where(
            ParentTaskReminder.task_id == task.id, ParentTaskReminder.period_key == key,
        )) is not None
        cards.append(ParentTaskCard(
            task=serialize_task(db, task, show_challenge=is_parent), period_key=key, reminded=reminded,
            status="done" if completed or (submission and submission.confirmed_at) else "pending" if submission else "todo",
            challenge_progress=progress,
            challenge_entry=submission.challenge_entry if is_parent and submission else None,
            challenge_version=as_utc(submission.submitted_at) if is_parent and submission and task.challenge else None,
        ))
    return cards


def pending_confirmations(db: Session, child: Member) -> list[ParentTaskSubmissionOut]:
    rows = db.scalars(select(ParentTaskSubmission).join(ParentTask).where(
        ParentTask.family_id == child.family_id, ParentTaskSubmission.child_id == child.id,
        ParentTaskSubmission.confirmed_at.is_(None),
    ).order_by(ParentTaskSubmission.submitted_at, ParentTaskSubmission.id))
    return [serialize_submission(db, row, child.family_id) for row in rows]
