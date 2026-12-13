from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models, services, timeutils
from app.models import ParentTask, PointTransaction, Submission, Task
from test_mvp import child_id, login_child, login_parent, make_goal, setup
from test_parent_tasks import (
    DASHBOARD,
    HOME,
    TASKS as PARENT_TASKS,
    _confirm,
    _create_task,
    _deposit,
    _deposit_balances,
    _json,
    _submit as submit_parent_task,
)
from test_p1 import make_task


def test_deleted_task_hides_from_lists_but_pending_submission_remains_reviewable(client):
    parent = setup(client)["member"]
    cid = child_id(client)
    goal = make_goal(client, cid)
    task = make_task(client, cid, title="Keep the history", points=30, goal_id=goal["id"])

    login_child(client)
    pending = client.post("/api/submissions", data={"task_id": str(task["id"])})
    assert pending.status_code == 200, pending.text
    pending_row = pending.json()

    login_parent(client)
    deleted = _json(client.delete(f"/api/tasks/{task['id']}"))
    assert deleted == {"message": "任务已删除"}
    assert _json(client.delete(f"/api/tasks/{task['id']}")) == deleted
    assert _json(client.get("/api/tasks", params={"include_inactive": "true"})) == []
    assert _json(client.get("/api/submissions/pending"))[0]["task_title"] == task["title"]
    assert client.patch(f"/api/tasks/{task['id']}", json={"active": True}).status_code == 404
    assert client.put(f"/api/tasks/{task['id']}/pause", json={"paused": True}).status_code == 404
    assert client.post("/api/submissions", data={"task_id": str(task["id"])}).status_code == 404
    assert client.post(
        "/api/submissions/backfill",
        json={"task_id": task["id"], "completed_on": datetime.now(timezone.utc).date().isoformat()},
    ).status_code == 404
    assert client.get(DASHBOARD).status_code == 200
    dashboard = client.get(DASHBOARD).json()
    assert task["id"] not in {row["id"] for row in dashboard["today_tasks"]}

    with Session(client.app.state.engine) as db:
        stored = db.get(Task, task["id"])
        first_deleted_at = stored.deleted_at
        assert stored.active is False
        assert db.get(Submission, pending_row["id"]) is not None

    login_child(client)
    assert task["id"] not in {row["id"] for row in _json(client.get(HOME))["today_tasks"]}
    login_parent(client)
    approved = _json(client.post(
        f"/api/submissions/{pending_row['id']}/review", json={"approve": True},
    ))
    assert approved["status"] == "approved"
    assert approved["task_title"] == task["title"]
    assert _json(client.get(f"/api/points?child_id={cid}"))["balance"] == 30
    stats = _json(client.get(f"/api/stats?child_id={cid}&period=week"))
    assert stats["task_completion"]["approved"] == 1
    assert stats["task_points"] == 30

    with Session(client.app.state.engine) as db:
        stored = db.get(Task, task["id"])
        assert stored.deleted_at == first_deleted_at
        assert db.scalar(select(PointTransaction).where(
            PointTransaction.kind == "task", PointTransaction.ref_id == pending_row["id"],
        )) is not None


def test_deleted_task_review_keeps_streak_bonus_for_pending_submission(client, monkeypatch):
    setup(client)
    cid = child_id(client)
    local_tz = ZoneInfo("Asia/Shanghai")
    now = datetime(2026, 11, 28, 12, tzinfo=local_tz)

    def set_time(value):
        nonlocal now
        now = value

    for module in (models, services, timeutils):
        monkeypatch.setattr(module, "utcnow", lambda: now.astimezone(timezone.utc))

    task = make_task(
        client,
        cid,
        points=10,
        streak_threshold_days=3,
        streak_bonus_percent=25,
    )
    with Session(client.app.state.engine) as db:
        stored = db.get(Task, task["id"])
        stored.created_at = now.astimezone(timezone.utc)
        db.commit()
    for day in (28, 29):
        set_time(datetime(2026, 11, day, 12, tzinfo=local_tz))
        response = client.post("/api/submissions", data={"task_id": str(task["id"])})
        assert response.status_code == 200, response.text
        assert response.json()["status"] == "approved"
    task_view = _json(client.get("/api/tasks"))[0]
    assert task_view["streak_days"] == 2

    login_child(client)
    set_time(datetime(2026, 11, 30, 12, tzinfo=local_tz))
    pending = client.post("/api/submissions", data={"task_id": str(task["id"])})
    assert pending.status_code == 200, pending.text
    assert pending.json()["status"] == "pending"

    login_parent(client)
    _json(client.delete(f"/api/tasks/{task['id']}"))
    approved = _json(client.post(
        f"/api/submissions/{pending.json()['id']}/review", json={"approve": True},
    ))
    assert (approved["status"], approved["bonus_points"], approved["bonus_percent"]) == (
        "approved", 3, 25,
    )


@pytest.fixture
def household(client):
    parent = setup(client)["member"]
    cid = child_id(client)
    child = next(member for member in _json(client.get("/api/members")) if member["id"] == cid)
    return parent, child


def test_deleted_parent_task_allows_confirmation_and_deposit(client, household):
    parent, child = household
    task = _create_task(client, child, parent, title="Preserve parent work", points=45)
    submission = _json(submit_parent_task(client, task), 201)

    assert _json(client.delete(f"{PARENT_TASKS}/{task['id']}")) == {"message": "任务已删除"}
    assert _json(client.get(PARENT_TASKS)) == []
    assert client.patch(f"{PARENT_TASKS}/{task['id']}", json={"active": True}).status_code == 404
    assert client.post(f"{PARENT_TASKS}/{task['id']}/submissions", json={"note": "again"}).status_code == 404

    login_child(client)
    assert client.post(f"{PARENT_TASKS}/{task['id']}/reminders").status_code == 404
    home = _json(client.get(HOME))
    assert task["id"] not in {row["task"]["id"] for row in home["parent_tasks"]}
    assert [row["id"] for row in home["parent_task_confirmations"]] == [submission["id"]]
    confirmed = _json(_confirm(client, submission))
    assert confirmed["confirmed_at"] is not None

    login_parent(client)
    assert _deposit_balances(client)[0]["available_points"] == 45
    result = _json(_deposit(client, child, 45), 201)
    assert result["available_points"] == 0
    assert _deposit_balances(client) == []

    with Session(client.app.state.engine) as db:
        stored = db.get(ParentTask, task["id"])
        assert stored.deleted_at is not None
        assert len(db.scalars(select(PointTransaction).where(
            PointTransaction.kind == "parent_task",
        )).all()) == 1
