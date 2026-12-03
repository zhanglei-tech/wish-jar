from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import services, timeutils
from app.models import PointTransaction, Task
from test_p1 import child_id, login_child, make_task, setup


@pytest.fixture
def clock(monkeypatch):
    now = datetime.now(timezone.utc)
    local = ZoneInfo("Asia/Shanghai")

    def at(value):
        nonlocal now
        now = datetime.fromisoformat(value).replace(tzinfo=local).astimezone(timezone.utc)

    for module in (services, timeutils):
        monkeypatch.setattr(module, "utcnow", lambda: now)
    return at


def checked(response, status=200):
    assert response.status_code == status, response.text
    return response.json()


def seeded_task(client, cid, **kwargs):
    task_id = make_task(client, cid, **kwargs)["id"]
    with Session(client.app.state.engine) as db:
        db.get(Task, task_id).created_at = timeutils.utcnow()
        db.commit()
    return task_id


def submit(client, task_id, status=200):
    return checked(client.post("/api/submissions", data={"task_id": str(task_id)}), status)


def backfill(client, task_id, completed_on, note="漏记补卡", status=200):
    return checked(
        client.post(
            "/api/submissions/backfill",
            json={"task_id": task_id, "completed_on": completed_on, "note": note},
        ),
        status,
    )


def test_backfill_restores_task_and_child_streak(client, clock):
    setup(client)
    cid = child_id(client)
    clock("2026-11-28T09:00")
    task_id = seeded_task(client, cid, title="写作业")

    for day in ("2026-11-28", "2026-11-29", "2026-12-01"):
        clock(f"{day}T20:00")
        submit(client, task_id)

    clock("2026-12-02T20:00")
    result = backfill(client, task_id, "2026-11-30")
    assert result["status"] == "approved"
    assert result["backfilled"] is True
    assert result["completed_on"] == "2026-11-30"
    assert result["points_awarded"] == 10

    dashboard = checked(client.get("/api/parent/dashboard"))
    task = next(row for row in dashboard["today_tasks"] if row["id"] == task_id)
    assert task["streak_days"] == 4

    assert "已有打卡记录" in backfill(client, task_id, "2026-11-30", status=400)["detail"]

    login_child(client)
    home = checked(client.get("/api/child/home"))
    assert home["streak_days"] == 4

    with Session(client.app.state.engine) as db:
        note = db.scalar(
            select(PointTransaction.note).where(
                PointTransaction.kind == "task",
                PointTransaction.ref_type == "submission",
                PointTransaction.ref_id == result["id"],
            )
        )
    assert note == "完成任务：写作业（补记 2026-11-30）"


def test_backfill_settles_streak_bonus_on_completed_day(client, clock):
    setup(client)
    cid = child_id(client)
    clock("2026-11-28T09:00")
    task_id = seeded_task(
        client,
        cid,
        title="写作业",
        points=10,
        streak_threshold_days=3,
        streak_bonus_percent=25,
    )
    clock("2026-11-28T20:00")
    assert submit(client, task_id)["bonus_points"] == 0
    clock("2026-11-29T20:00")
    assert submit(client, task_id)["bonus_points"] == 0

    clock("2026-12-01T20:00")
    result = backfill(client, task_id, "2026-11-30")
    assert result["bonus_points"] == 3
    assert result["bonus_percent"] == 25

    todays = submit(client, task_id)
    assert todays["bonus_points"] == 3


def test_backfill_counts_for_completed_week_in_stats(client, clock):
    setup(client)
    cid = child_id(client)
    clock("2026-11-23T09:00")
    task_id = seeded_task(client, cid, title="写作业")
    for day in ("2026-11-25", "2026-11-26"):
        clock(f"{day}T20:00")
        submit(client, task_id)

    clock("2026-11-30T20:00")
    backfill(client, task_id, "2026-11-27")

    stats = checked(
        client.get(
            "/api/stats",
            params={
                "period": "week",
                "child_id": cid,
                "anchor": "2026-11-25",
            },
        )
    )
    assert stats["task_completion"]["approved"] == 3
    assert stats["task_completion"]["expected"] == 7
    assert stats["task_points"] == 30

    current_week = checked(
        client.get(
            "/api/stats",
            params={
                "period": "week",
                "child_id": cid,
                "anchor": "2026-11-30",
            },
        )
    )
    assert current_week["task_points"] == 0


@pytest.mark.parametrize(
    "completed_on, detail",
    [
        ("2026-12-02", "只能补记今天以前的日期"),
        ("2026-11-20", "只能补记最近 7 天内的任务"),
    ],
)
def test_backfill_rejects_out_of_range_dates(client, clock, completed_on, detail):
    setup(client)
    cid = child_id(client)
    clock("2026-11-15T09:00")
    task_id = seeded_task(client, cid, title="写作业")
    clock("2026-12-02T20:00")
    assert detail in backfill(client, task_id, completed_on, status=400)["detail"]


def test_backfill_rejects_wrong_type_non_applicable_and_paused_days(client, clock):
    setup(client)
    cid = child_id(client)
    clock("2026-11-28T09:00")
    weekly_id = seeded_task(client, cid, title="每周任务", task_type="weekly")
    weekday_id = seeded_task(client, cid, title="周一任务", active_weekdays=[1])
    paused_id = seeded_task(client, cid, title="暂停任务")

    clock("2026-12-03T20:00")
    assert "只有每日任务" in backfill(client, weekly_id, "2026-12-02", status=400)["detail"]
    assert "适用日" in backfill(client, weekday_id, "2026-12-02", status=400)["detail"]

    with Session(client.app.state.engine) as db:
        task = db.get(Task, paused_id)
        task.pause_periods = [{"start": "2026-12-01", "end": "2026-12-03"}]
        db.commit()
    assert "适用日" in backfill(client, paused_id, "2026-12-02", status=400)["detail"]


def test_child_cannot_backfill(client, clock):
    setup(client)
    cid = child_id(client)
    clock("2026-11-28T09:00")
    task_id = seeded_task(client, cid, title="写作业")
    clock("2026-12-03T20:00")
    login_child(client)
    response = client.post(
        "/api/submissions/backfill",
        json={"task_id": task_id, "completed_on": "2026-12-02", "note": "我自己补"},
    )
    assert response.status_code == 403
