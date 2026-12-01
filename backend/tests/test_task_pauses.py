from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy.orm import Session

from app import services, timeutils
from app.models import Family, Member, Task
from test_p1 import approve_submission, child_id, login_child, login_parent, make_task, setup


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


def pause(client, task_id, paused=True, status=200):
    return checked(client.put(f"/api/tasks/{task_id}/pause", json={"paused": paused}), status)


def submit(client, task_id, status=200):
    return checked(client.post("/api/submissions", data={"task_id": str(task_id)}), status)


def seeded_task(client, cid, **kwargs):
    task_id = make_task(client, cid, **kwargs)["id"]
    with Session(client.app.state.engine) as db:
        db.get(Task, task_id).created_at = timeutils.utcnow()
        db.commit()
    return task_id


@pytest.mark.parametrize("run_before,missed_last,run_after", [(7, False, 8), (6, False, 7), (7, True, 1)])
def test_holiday_preserves_only_consecutive_applicable_days(client, clock, run_before, missed_last, run_after):
    setup(client)
    cid = child_id(client)
    clock("2026-09-21T09:00")
    task_id = seeded_task(client, cid, title="写作业", active_weekdays=[1, 2, 3, 4], streak_bonus_percent=20)
    prior_days = ["09-21", "09-22", "09-23", "09-24", "09-28", "09-29", "09-30"]
    days_to_complete = prior_days[-run_before:]
    if missed_last:
        days_to_complete = days_to_complete[:-1]
    for index, day in enumerate(days_to_complete, 1):
        clock(f"2026-{day}T10:00")
        assert submit(client, task_id)["bonus_points"] == (2 if index >= 7 else 0)

    clock("2026-10-01T09:00")
    changed = pause(client, task_id)
    assert changed["pause_status"] == "paused"
    assert changed["streak_days"] == (0 if missed_last else run_before)
    assert pause(client, task_id)["pause_status"] == "paused"
    dashboard = checked(client.get("/api/parent/dashboard"))
    assert not any(row["id"] == task_id for row in dashboard["today_tasks"])
    assert "暂停" in submit(client, task_id, 400)["detail"]
    once_id = seeded_task(client, cid, title="国庆活动", task_type="once")
    pause(client, once_id, status=400)

    login_child(client)
    home = checked(client.get("/api/child/home"))
    assert [row["id"] for row in home["today_tasks"]] == [once_id]
    submit(client, task_id, 400)
    activity = submit(client, once_id)
    login_parent(client)
    assert approve_submission(client, activity["id"])["bonus_points"] == 0

    clock("2026-10-08T09:00")
    resumed = pause(client, task_id, False)
    assert resumed["pause_status"] == "normal"
    assert resumed["streak_days"] == (0 if missed_last else run_before)
    login_child(client)
    home = checked(client.get("/api/child/home"))
    assert [row["id"] for row in home["today_tasks"]] == [task_id]
    resumed_submission = submit(client, task_id)
    login_parent(client)
    assert approve_submission(client, resumed_submission["id"])["bonus_points"] == (2 if run_after >= 7 else 0)
    assert pause(client, task_id, False)["streak_days"] == run_after
    params = {"child_id": cid, "period": "month"}
    rate = checked(client.get("/api/stats", params=params))["task_completion"]
    assert (rate["approved"], rate["expected"]) == (2, 2)
    exported = client.get("/api/stats/export", params=params)
    assert exported.status_code == 200, exported.text
    assert "任务完成率,2/2" in exported.text

    clock("2026-10-12T09:00")
    pause(client, task_id)
    clock("2026-10-13T09:00")
    assert pause(client, task_id, False)["streak_days"] == run_after
    assert submit(client, task_id)["bonus_points"] == (2 if run_after >= 7 else 0)


def test_today_submission_and_family_midnight(client, clock):
    setup(client)
    cid = child_id(client)
    clock("2026-09-30T23:58")
    task_id = seeded_task(client, cid)
    assert pause(client, task_id)["pause_status"] == "paused"
    assert pause(client, task_id, False)["pause_status"] == "normal"

    login_child(client)
    pause(client, task_id, status=403)
    pending = submit(client, task_id)
    assert pending["period_key"] == "2026-09-30"
    login_parent(client)
    assert pause(client, task_id)["pause_status"] == "scheduled"
    assert pause(client, task_id, False)["pause_status"] == "normal"
    assert pause(client, task_id)["pause_status"] == "scheduled"

    clock("2026-10-01T00:00")
    assert pause(client, task_id)["pause_status"] == "paused"
    assert approve_submission(client, pending["id"])["status"] == "approved"
    submit(client, task_id, 400)
    clock("2026-10-02T00:00")
    assert pause(client, task_id, False)["streak_days"] == 1
    assert submit(client, task_id)["period_key"] == "2026-10-02"


def test_pause_rejects_other_family_and_weekly_tasks(client):
    setup(client)
    weekly_id = make_task(client, child_id(client), task_type="weekly")["id"]
    pause(client, weekly_id, status=400)
    with Session(client.app.state.engine) as db:
        other_family = Family(name="另一个家庭")
        db.add(other_family)
        db.flush()
        child = Member(family_id=other_family.id, name="测试孩子", pin_hash="unused")
        db.add(child)
        db.flush()
        task = Task(family_id=other_family.id, child_id=child.id, title="其他家庭任务")
        db.add(task)
        db.flush()
        other_id = task.id
        db.commit()
    pause(client, other_id, status=404)
