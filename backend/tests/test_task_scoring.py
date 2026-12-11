from sqlalchemy import select

from app.models import PointTransaction
from test_backfill import checked, clock, seeded_task
from test_p1 import approve_submission, child_id, login_child, login_parent, make_task, setup

WEEKEND = {"mode": "manual", "tiers": [
    {"name": "周五完成", "points": 30}, {"name": "周六完成", "points": 20},
]}
DAILY = {"mode": "manual", "tiers": [
    {"name": "提前完成", "points": 30}, {"name": "晚些完成", "points": 20},
]}
EXAM = {"mode": "manual", "tiers": [
    {"name": "前 3 名", "points": 100}, {"name": "前 10 名", "points": 50},
]}


def submit(client, task_id, status=200, **fields):
    return checked(client.post("/api/submissions", data={"task_id": task_id, **fields}), status)


def today_task(client, task_id, parent=True):
    path = "/api/parent/dashboard" if parent else "/api/child/home"
    return next(row for row in checked(client.get(path))["today_tasks"] if row["id"] == task_id)


def test_weekly_manual_tiers_share_cycle_and_streak(client, clock):
    setup(client)
    cid = child_id(client)
    clock("2026-12-25T20:00")
    task_id = seeded_task(client, cid, task_type="weekly", scoring=WEEKEND,
                          streak_threshold_days=2, streak_bonus_percent=25)
    login_child(client)
    first = submit(client, task_id, tier_name="周五完成")
    assert first["scoring_tier"] == {"label": "周五完成", "points": 30}
    assert first["points_awarded"] == 0
    login_parent(client)
    approved = approve_submission(client, first["id"])
    assert approved["points_awarded"] == 30
    clock("2027-01-01T20:00")
    second = submit(client, task_id, tier_name="周六完成")
    assert second["period_key"] == "2026-W53"
    assert second["points_awarded"] == 20
    assert second["bonus_points"] == 5
    assert today_task(client, task_id)["streak_days"] == 2


def test_manual_tier_snapshot_and_rejected_retry(client, clock):
    setup(client)
    cid = child_id(client)
    clock("2026-12-07T17:00")
    task_id = seeded_task(client, cid, active_weekdays=[1, 2, 3, 4], scoring=DAILY)
    login_child(client)
    pending = submit(client, task_id, tier_name="提前完成")
    login_parent(client)
    checked(client.patch(f"/api/tasks/{task_id}", json={"scoring": {"mode": "fixed"}, "points": 90}))
    approved = approve_submission(client, pending["id"])
    assert approved["points_awarded"] == 30
    assert approved["scoring_tier"] == pending["scoring_tier"]
    clock("2026-12-08T17:00")
    assert submit(client, task_id)["points_awarded"] == 90


def test_parent_manual_backfill_and_transaction_date(client, clock):
    setup(client)
    cid = child_id(client)
    clock("2026-12-07T20:00")
    task_id = seeded_task(client, cid, scoring=DAILY)
    clock("2026-12-08T20:00")
    result = checked(client.post("/api/submissions/backfill", json={
        "task_id": task_id, "completed_on": "2026-12-07", "tier_name": "晚些完成",
    }))
    assert result["backfilled"] is True
    assert result["points_awarded"] == 20
    assert result["completed_on"] == "2026-12-07"
    with client.app.state.session_factory() as db:
        transaction = db.scalar(select(PointTransaction).where(PointTransaction.ref_id == result["id"]))
        assert transaction.created_at.isoformat() == "2026-12-07T12:00:00"


def test_manual_exam_requires_valid_tier_and_can_retry_rejected(client):
    setup(client)
    cid = child_id(client)
    task = make_task(client, cid, task_type="once", scoring=EXAM)
    login_child(client)
    assert "请选择" in submit(client, task["id"], 400)["detail"]
    pending = submit(client, task["id"], tier_name="前 10 名")
    login_parent(client)
    checked(client.post(f"/api/submissions/{pending['id']}/review", json={"approve": False}))
    result = submit(client, task["id"], tier_name="前 3 名")
    assert result["id"] == pending["id"]
    assert result["points_awarded"] == 100


def test_reject_legacy_timed_configuration(client):
    setup(client)
    cid = child_id(client)
    response = client.post("/api/tasks", json={
        "child_id": cid, "title": "旧时间任务", "scoring": {
            "mode": "timed", "tiers": [{"deadline": "22:00", "points": 20}],
        },
    })
    assert response.status_code == 422


def test_weekly_bonus_defaults_off_and_reset_after_disabling(client, clock):
    setup(client)
    cid = child_id(client)
    clock("2026-12-11T20:00")
    task = make_task(client, cid, task_type="weekly", streak_threshold_days=1)
    task_id = task["id"]
    assert task["streak_bonus_percent"] == 0
    assert submit(client, task_id)["bonus_points"] == 0
    clock("2026-12-12T20:00")
    checked(client.patch(f"/api/tasks/{task_id}", json={"active": False}))
    checked(client.patch(f"/api/tasks/{task_id}", json={"active": True, "streak_bonus_percent": 25}))
    assert today_task(client, task_id)["streak_days"] == 0
    clock("2026-12-19T20:00")
    assert submit(client, task_id)["bonus_points"] == 3
