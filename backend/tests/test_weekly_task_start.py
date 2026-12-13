import pytest

from test_backfill import checked, clock, seeded_task
from test_p1 import approve_submission, child_id, login_child, login_parent, make_task, setup
from test_task_scoring import WEEKEND, submit, today_task


def visible_task_ids(client, parent=True):
    path = "/api/parent/dashboard" if parent else "/api/child/home"
    return {row["id"] for row in checked(client.get(path))["today_tasks"]}


def test_weekly_start_hides_and_blocks_until_exact_time_for_both_roles(client, clock):
    setup(client)
    cid = child_id(client)
    clock("2026-12-11T17:59:59")
    task_id = seeded_task(client, cid, task_type="weekly", weekly_start_day=5,
                          weekly_start_time="18:00", scoring=WEEKEND)
    assert task_id not in visible_task_ids(client)
    assert "开始时间" in submit(client, task_id, 400, tier_name="周五完成")["detail"]
    login_child(client)
    assert task_id not in visible_task_ids(client, parent=False)
    assert "开始时间" in submit(client, task_id, 400, tier_name="周五完成")["detail"]
    clock("2026-12-11T18:00")
    assert task_id in visible_task_ids(client, parent=False)
    pending = submit(client, task_id, tier_name="周五完成")
    assert pending["status"] == "pending"
    submit(client, task_id, 400, tier_name="周六完成")
    login_parent(client)
    assert today_task(client, task_id)["status"] == "pending"
    assert approve_submission(client, pending["id"])["points_awarded"] == 30
    clock("2026-12-13T23:59:59")
    assert today_task(client, task_id)["status"] == "done"
    submit(client, task_id, 400, tier_name="周六完成")
    clock("2026-12-14T00:00")
    assert task_id not in visible_task_ids(client)
    submit(client, task_id, 400, tier_name="周五完成")
    clock("2026-12-18T18:00")
    assert today_task(client, task_id)["status"] == "todo"
    assert submit(client, task_id, tier_name="周五完成")["period_key"] == "2026-W51"


def test_weekly_start_remains_open_on_weekend_and_defaults_to_monday(client, clock):
    setup(client)
    cid = child_id(client)
    clock("2026-12-07T00:00")
    default = make_task(client, cid, task_type="weekly")
    assert default["weekly_start_day"] == 1
    assert default["weekly_start_time"] == "00:00"
    assert default["id"] in visible_task_ids(client)
    assert submit(client, default["id"])["status"] == "approved"
    weekend = make_task(client, cid, task_type="weekly", weekly_start_day=5,
                        weekly_start_time="18:00")
    clock("2026-12-13T23:59:59")
    assert weekend["id"] in visible_task_ids(client)
    assert submit(client, weekend["id"])["status"] == "approved"


def test_sunday_start_and_family_timezone(client, clock):
    setup(client)
    cid = child_id(client)
    task = make_task(client, cid, task_type="weekly", weekly_start_day=7,
                     weekly_start_time="23:59")
    # This instant is Sunday 23:58 UTC, even though the test clock uses Shanghai time.
    client.app.state.settings.timezone = "UTC"
    clock("2026-12-14T07:58")
    assert task["id"] not in visible_task_ids(client)
    submit(client, task["id"], 400)
    clock("2026-12-14T07:59")
    assert task["id"] in visible_task_ids(client)
    assert submit(client, task["id"])["period_key"] == "2026-W50"
    clock("2026-12-14T08:00")
    assert task["id"] not in visible_task_ids(client)


def test_edit_start_preserves_pending_review_and_weekly_streak(client, clock):
    setup(client)
    cid = child_id(client)
    clock("2026-12-11T18:00")
    task_id = seeded_task(client, cid, task_type="weekly", weekly_start_day=5,
                          weekly_start_time="18:00", streak_threshold_days=2,
                          streak_bonus_percent=25)
    login_child(client)
    pending = submit(client, task_id)
    login_parent(client)
    saved = checked(client.patch(f"/api/tasks/{task_id}", json={
        "weekly_start_day": 6, "weekly_start_time": "19:30",
    }))
    assert (saved["weekly_start_day"], saved["weekly_start_time"]) == (6, "19:30")
    assert task_id not in visible_task_ids(client)
    assert approve_submission(client, pending["id"])["points_awarded"] == 10
    clock("2026-12-14T09:00")
    task = next(row for row in checked(client.get("/api/tasks")) if row["id"] == task_id)
    assert task["streak_days"] == 1
    assert task_id not in visible_task_ids(client)
    clock("2026-12-19T19:30")
    second = submit(client, task_id)
    assert second["bonus_points"] == 3
    assert today_task(client, task_id)["streak_days"] == 2
    checked(client.patch(f"/api/tasks/{task_id}", json={"title": "周末作业"}))
    assert today_task(client, task_id)["weekly_start_time"] == "19:30"


@pytest.mark.parametrize("fields", [
    {"weekly_start_day": 0}, {"weekly_start_day": 8},
    {"weekly_start_time": "24:00"}, {"weekly_start_time": "18:60"},
    {"weekly_start_time": "9:00"}, {"weekly_start_time": "18:00:00"},
    {"weekly_start_time": ""},
])
def test_reject_invalid_weekly_start_on_create_and_update(client, fields):
    setup(client)
    cid = child_id(client)
    task = make_task(client, cid, task_type="weekly")
    checked(client.post("/api/tasks", json={
        "child_id": cid, "title": "周任务", "task_type": "weekly", **fields,
    }), 422)
    checked(client.patch(f"/api/tasks/{task['id']}", json=fields), 422)


@pytest.mark.parametrize("task_type", ["daily", "once"])
def test_other_periods_ignore_weekly_start(client, clock, task_type):
    setup(client)
    cid = child_id(client)
    clock("2026-12-07T09:00")
    task = make_task(client, cid, task_type=task_type, weekly_start_day=7,
                     weekly_start_time="23:59")
    assert task["id"] in visible_task_ids(client)
    assert submit(client, task["id"])["status"] == "approved"
