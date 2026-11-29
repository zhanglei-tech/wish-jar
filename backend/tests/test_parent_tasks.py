import csv
import io
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Barrier
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from app import services, timeutils
from app.auth import hash_pin
from app.models import Family, Member, PointTransaction
from test_mvp import child_id, login_child, login_parent, make_goal, setup
from test_p1 import make_task


TASKS = "/api/parent-tasks"
HOME = "/api/child/home"
DASHBOARD = "/api/parent/dashboard"
SECOND_PARENT_PIN = "2345"
OTHER_CHILD_PIN = "6789"
SHANGHAI = ZoneInfo("Asia/Shanghai")


def _json(response, status=200):
    assert response.status_code == status, response.text
    return response.json()


def _member(client, role, name, pin):
    return _json(client.post("/api/members", json={"role": role, "name": name, "pin": pin}))


@pytest.fixture
def household(client):
    parent = setup(client)["member"]
    cid = child_id(client)
    child = next(member for member in _json(client.get("/api/members")) if member["id"] == cid)
    return parent, child


@pytest.fixture
def clock(monkeypatch):
    from app import parent_tasks

    now = datetime.now(timezone.utc)

    def set_time(value):
        nonlocal now
        now = value

    for module in (parent_tasks, services, timeutils):
        monkeypatch.setattr(module, "utcnow", lambda: now.astimezone(timezone.utc))
    return set_time


def _task_payload(child, parent, **overrides):
    return {
        "child_id": child["id"],
        "assigned_parent_id": parent["id"],
        "title": "Water the plants",
        "description": "Check the soil first",
        "points": 150,
        "task_type": "daily",
        "active_weekdays": list(range(1, 8)),
        "active": True,
        **overrides,
    }


def _create_task(client, child, parent, **overrides):
    return _json(client.post(TASKS, json=_task_payload(child, parent, **overrides)), 201)


def _submit(client, task, note="Done"):
    return client.post(f"{TASKS}/{task['id']}/submissions", json={"note": note})


def _remind(client, task):
    return client.post(f"{TASKS}/{task['id']}/reminders")


def _confirm(client, submission):
    return client.patch(f"/api/parent-task-submissions/{submission['id']}/confirmation")


def _deposit(client, child, amount, last_deposit_id=None):
    return client.post(f"/api/parent-task-deposits/{child['id']}", json={
        "amount": amount, "last_deposit_id": last_deposit_id,
    })


def _deposit_balances(client):
    return _json(client.get(DASHBOARD))["parent_task_deposit_balances"]


def _card(view, task):
    return next(card for card in view["parent_tasks"] if card["task"]["id"] == task["id"])


def _contributions(report):
    return {row["member_id"]: row for row in report["contributors"]}


def _contributor(member, points, completed_tasks):
    return {
        "member_id": member["id"],
        "member_name": member["name"],
        "role": member["role"],
        "points": points,
        "completed_tasks": completed_tasks,
    }


def test_parent_task_workflow_preserves_child_progress_and_funds_redemption(client, household, clock):
    parent, child = household
    cid = child["id"]
    # Three personal earning dates give the wish a nonempty estimate to compare.
    today = datetime.now(timezone.utc).astimezone(SHANGHAI).replace(
        hour=12, minute=0, second=0, microsecond=0,
    )
    goal = make_goal(client, cid)
    personal = make_task(client, cid, goal_id=goal["id"], points=10)
    for days_ago in (2, 1, 0):
        clock(today - timedelta(days=days_ago))
        result = _json(client.post("/api/submissions", data={"task_id": personal["id"]}))
        assert result["status"] == "approved"
    reward = _json(client.post("/api/rewards", json={
        "title": "A test wish", "value": 150, "unit": "points", "is_long_term": True,
    }))
    _json(client.patch(f"/api/members/{cid}", json={"approval_required": False}))
    task = _create_task(client, child, parent)
    dashboard = _json(client.get(DASHBOARD))
    assert _card(dashboard, task)["status"] == "todo"
    assert [row["id"] for row in dashboard["today_tasks"]] == [personal["id"]]
    week_before = dashboard["children"][0]["week_earned"]

    login_child(client)
    before = _json(client.get(HOME))
    assert before["balance"] == 30
    assert before["long_term_rewards"][0]["estimated_days"] is not None
    assert _card(before, task)["status"] == "todo"
    assert before["parent_task_confirmations"] == []
    rate_before = _json(client.get("/api/stats"))["task_completion"]
    for _ in range(2):
        reminder = _remind(client, task)
        assert reminder.status_code == 204, reminder.text
        assert reminder.content == b""

    login_parent(client)
    assert _card(_json(client.get(DASHBOARD)), task)["reminded"] is True
    submission = _json(_submit(client, task, "Finished before lunch"), 201)
    assert submission["confirmed_at"] is None
    assert submission["period_key"] == today.date().isoformat()
    duplicate = _submit(client, task)
    assert duplicate.status_code == 409, duplicate.text
    edited = _json(client.patch(f"{TASKS}/{task['id']}", json={"title": "New title", "points": 1}))
    assert (edited["title"], edited["points"]) == ("New title", 1)
    dashboard = _json(client.get(DASHBOARD))
    assert dashboard["pending_submissions"] == []
    assert _card(dashboard, task)["status"] == "pending"
    assert _card(dashboard, task)["reminded"] is False

    login_child(client)
    pending = _json(client.get(HOME))
    assert pending["balance"] == 30
    assert _json(client.get("/api/points"))["breakdown"]["parent_support"] == 0
    assert _card(pending, task)["status"] == "pending"
    assert pending["parent_task_confirmations"] == [{
        "id": submission["id"], "task_id": task["id"], "task_title": task["title"],
        "child_id": cid, "assigned_parent_id": parent["id"], "assigned_parent_name": parent["name"],
        "points": 150, "note": "Finished before lunch", "period_key": today.date().isoformat(),
        "submitted_at": submission["submitted_at"], "confirmed_at": None,
    }]
    confirmed = _json(_confirm(client, submission))
    assert confirmed["confirmed_at"] is not None
    assert (confirmed["task_title"], confirmed["points"]) == (task["title"], 150)
    assert _confirm(client, submission).status_code == 409
    after = _json(client.get(HOME))
    assert after["parent_task_confirmations"] == []
    assert _card(after, task)["status"] == "done"
    for field in ("lifetime_earned", "level", "level_progress", "streak_days", "badges", "goals", "today_tasks"):
        assert after[field] == before[field], field
    assert after["long_term_rewards"][0]["estimated_days"] == before["long_term_rewards"][0]["estimated_days"]
    assert _json(client.get("/api/stats"))["task_completion"] == rate_before
    assert (after["balance"], after["available"], after["locked"]) == (30, 30, 0)
    assert _json(client.get("/api/points"))["breakdown"]["parent_support"] == 0

    login_parent(client)
    assert _deposit_balances(client) == [{
        "child_id": cid, "child_name": child["name"], "available_points": 150, "last_deposit_id": None,
    }]
    assert _deposit(client, child, 151).status_code == 409
    for invalid in (0, -1, 1.25, "1", True):
        assert _deposit(client, child, invalid).status_code == 422
    first = _json(_deposit(client, child, 60), 201)
    assert first["available_points"] == 90
    assert _deposit_balances(client) == [first]
    assert _deposit(client, child, 60).status_code == 409
    login_child(client)
    points = _json(client.get("/api/points"))
    assert (points["balance"], points["available"], points["breakdown"]["parent_support"]) == (90, 90, 60)
    login_parent(client)
    final = _json(_deposit(client, child, 90, first["last_deposit_id"]), 201)
    assert final["available_points"] == 0
    assert _deposit_balances(client) == []
    login_child(client)
    for ledger in (_json(client.get(HOME))["recent_transactions"], _json(client.get("/api/points"))["transactions"]):
        rows = [row for row in ledger if row["kind"] == "parent_task"]
        assert sorted((row["delta"], row["contributor_name"]) for row in rows) == [
            (60, parent["name"]), (90, parent["name"]),
        ]

    _json(client.post("/api/savings/lock", json={"reward_id": reward["id"], "amount": 150}))
    points = _json(client.get("/api/points"))
    assert (points["balance"], points["available"], points["locked"]) == (180, 30, 150)
    assert points["breakdown"] == {
        "own_earned": 30, "parent_support": 150, "redemption_delta": 0, "adjustment_delta": 0,
    }
    redemption = _json(client.post("/api/redemptions", json={"reward_id": reward["id"]}))
    assert _json(client.get("/api/points"))["breakdown"]["redemption_delta"] == 0
    login_parent(client)
    dashboard = _json(client.get(DASHBOARD))
    assert _card(dashboard, task)["status"] == "done"
    assert dashboard["children"][0]["week_earned"] == week_before + 150
    _json(client.post(f"/api/redemptions/{redemption['id']}/review", json={"approve": True}))
    points = _json(client.get(f"/api/points?child_id={cid}&limit=1"))
    assert (points["balance"], points["available"], points["locked"], points["lifetime_earned"]) == (30, 30, 0, 30)
    assert len(points["transactions"]) == 1
    assert points["breakdown"] == {
        "own_earned": 30, "parent_support": 150, "redemption_delta": -150, "adjustment_delta": 0,
    }
    assert sum(points["breakdown"].values()) == points["balance"]


def test_statistics_and_csv_attribute_task_points_and_counts_to_actual_contributors(client, household, clock):
    parent, child = household
    second = _member(client, "parent", "Second helper", SECOND_PARENT_PIN)
    other_child = _member(client, "child", "Other child", OTHER_CHILD_PIN)
    personal = make_task(client, child["id"], points=20, streak_threshold_days=1, streak_bonus_percent=50)
    rejected = make_task(client, child["id"], points=90, task_type="once")
    earned = _create_task(client, child, second, points=40, task_type="once")
    zero = _create_task(client, child, parent, points=0, task_type="once")
    pending = _create_task(client, child, second, points=100)

    login_parent(client, second["id"], pin=SECOND_PARENT_PIN)
    proxy = _json(client.post("/api/submissions", data={"task_id": personal["id"]}))
    assert (proxy["status"], proxy["bonus_points"]) == ("approved", 10)
    paid_submission = _json(_submit(client, earned), 201)
    _json(_submit(client, pending), 201)

    login_child(client)
    denied = _json(client.post("/api/submissions", data={"task_id": rejected["id"]}))
    _json(_confirm(client, paid_submission))
    login_parent(client, second["id"], pin=SECOND_PARENT_PIN)
    assert _deposit_balances(client)[0]["available_points"] == 40
    _json(_deposit(client, child, 40), 201)
    login_parent(client)
    assert _deposit_balances(client) == []
    _json(client.post(f"/api/submissions/{denied['id']}/review", json={"approve": False}))
    zero_submission = _json(_submit(client, zero), 201)
    _json(client.post("/api/points/adjust", json={
        "child_id": child["id"], "delta": 7, "note": "Test adjustment",
    }))
    login_child(client)
    _json(_confirm(client, zero_submission))
    report = _json(client.get("/api/stats?period=week"))
    assert (report["task_points"], report["bonus_points"], report["parent_task_points"]) == (20, 10, 40)
    assert (report["adjusted_points"], report["net_points"], report["task_completion"]["approved"]) == (7, 77, 1)
    expected = {
        member["id"]: _contributor(member, points, count)
        for member, points, count in ((child, 30, 1), (parent, 0, 1), (second, 40, 1))
    }
    assert _contributions(report) == expected
    assert client.get("/api/stats/export").status_code == 403

    login_parent(client)
    params = {"child_id": child["id"], "period": "week"}
    assert _contributions(_json(client.get("/api/stats", params=params))) == expected
    other = _json(client.get("/api/stats", params={**params, "child_id": other_child["id"]}))
    assert other["parent_task_points"] == 0
    assert all(row["points"] == row["completed_tasks"] == 0 for row in other["contributors"])
    export = client.get("/api/stats/export", params=params)
    assert export.status_code == 200, export.text
    rows = list(csv.reader(io.StringIO(export.content.decode("utf-8-sig"))))
    for row in expected.values():
        assert any(row["member_name"] in cells and cells[-2:] == [
            str(row["points"]), str(row["completed_tasks"]),
        ] for cells in rows), rows
    assert any(len(cells) == 2 and cells[1] == "40" for cells in rows), rows


def test_independent_requests_confirm_once_and_deposit_once_per_balance(client, household):
    parent, child = household
    task = _create_task(client, child, parent, points=42, task_type="once")
    submission = _json(_submit(client, task), 201)
    assert submission["period_key"] == "once"
    barrier = Barrier(2)

    def confirm_together(session):
        barrier.wait(timeout=10)
        return _confirm(session, submission)

    with TestClient(client.app) as first, TestClient(client.app) as second:
        login_child(first)
        login_child(second)
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(confirm_together, (first, second)))
    assert sorted(response.status_code for response in responses) == [200, 409], [r.text for r in responses]
    assert _json(client.get(f"/api/points?child_id={child['id']}"))["balance"] == 0
    assert _deposit_balances(client)[0]["available_points"] == 42

    def deposit_together(session):
        barrier.wait(timeout=10)
        return _deposit(session, child, 20)

    with TestClient(client.app) as first, TestClient(client.app) as second:
        login_parent(first)
        login_parent(second)
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(deposit_together, (first, second)))
    assert sorted(response.status_code for response in responses) == [201, 409], [r.text for r in responses]
    assert _deposit_balances(client)[0]["available_points"] == 22
    points = _json(client.get(f"/api/points?child_id={child['id']}"))
    assert points["balance"] == 20
    assert [row["delta"] for row in points["transactions"] if row["kind"] == "parent_task"] == [20]
    report = _json(client.get(f"/api/stats?child_id={child['id']}"))
    assert _contributions(report)[parent["id"]] == _contributor(parent, 20, 1)


def test_late_confirmation_uses_local_confirmation_week_even_after_disabling_task_and_parent(client, household, clock):
    parent, child = household
    assigned = _member(client, "parent", "Late helper", SECOND_PARENT_PIN)
    clock(datetime(2026, 11, 1, 15, 55, tzinfo=timezone.utc))  # Sunday in Shanghai
    task = _create_task(client, child, assigned, points=18, task_type="weekly")
    reminder_only = _create_task(client, child, assigned, title="Tomorrow too", active_weekdays=[1, 7])
    sunday_only = _create_task(client, child, assigned, title="Sunday only", active_weekdays=[7])
    login_child(client)
    assert _remind(client, reminder_only).status_code == 204
    login_parent(client, assigned["id"], pin=SECOND_PARENT_PIN)
    pending = _json(_submit(client, task), 201)
    assert pending["period_key"] == "2026-W44"
    assert _card(_json(client.get(DASHBOARD)), reminder_only)["reminded"] is True

    clock(datetime(2026, 11, 1, 16, 5, tzinfo=timezone.utc))  # Monday in Shanghai
    dashboard = _json(client.get(DASHBOARD))
    assert _card(dashboard, task)["period_key"] == "2026-W45"
    assert _card(dashboard, task)["status"] == "todo"
    assert _card(dashboard, reminder_only)["reminded"] is False
    assert _card(dashboard, reminder_only)["period_key"] == "2026-11-02"
    assert sunday_only["id"] not in {row["task"]["id"] for row in dashboard["parent_tasks"]}
    assert _submit(client, sunday_only).status_code in (400, 409)
    login_parent(client, parent["id"])
    _json(client.patch(f"{TASKS}/{task['id']}", json={"active": False, "points": 0}))
    _json(client.patch(f"/api/members/{assigned['id']}", json={"is_active": False}))

    login_child(client)
    home = _json(client.get(HOME))
    assert home["balance"] == 0
    assert task["id"] not in {row["task"]["id"] for row in home["parent_tasks"]}
    assert [row["id"] for row in home["parent_task_confirmations"]] == [pending["id"]]
    confirmed = _json(_confirm(client, pending))
    assert (confirmed["period_key"], confirmed["points"]) == ("2026-W44", 18)
    old = _json(client.get("/api/stats?period=week&anchor=2026-11-01"))
    new = _json(client.get("/api/stats?period=week&anchor=2026-11-02"))
    assert old["parent_task_points"] == 0
    assert all(row["completed_tasks"] == 0 for row in old["contributors"])
    assert new["parent_task_points"] == new["net_points"] == 0
    assert _contributions(new)[assigned["id"]] == _contributor(assigned, 0, 1)

    clock(datetime(2026, 11, 9, 12, tzinfo=timezone.utc))
    login_parent(client, parent["id"])
    assert _deposit_balances(client) == []
    assert _deposit(client, child, 18).status_code == 409
    _json(client.patch(f"/api/members/{assigned['id']}", json={"is_active": True}))
    login_parent(client, assigned["id"], pin=SECOND_PARENT_PIN)
    assert _deposit_balances(client)[0]["available_points"] == 18
    _json(_deposit(client, child, 18), 201)
    report = _json(client.get("/api/stats", params={"child_id": child["id"], "period": "week", "anchor": "2026-11-09"}))
    assert report["parent_task_points"] == report["net_points"] == 18
    assert _contributions(report)[assigned["id"]] == _contributor(assigned, 18, 0)


def test_parent_task_roles_filters_and_family_boundaries(client, household):
    parent, child = household
    second = _member(client, "parent", "Other helper", SECOND_PARENT_PIN)
    other_child = _member(client, "child", "Other beneficiary", OTHER_CHILD_PIN)
    task = _create_task(client, child, parent, title="Private task")
    other_task = _create_task(client, other_child, second, title="Other task")
    assert {row["id"] for row in _json(client.get(TASKS))} == {task["id"], other_task["id"]}
    assert [row["id"] for row in _json(client.get(TASKS, params={"child_id": child["id"]}))] == [task["id"]]
    for patch in ({"child_id": other_child["id"]}, {"assigned_parent_id": second["id"]}, {"task_type": "weekly"}):
        response = client.patch(f"{TASKS}/{task['id']}", json=patch)
        assert response.status_code == 422, response.text
    for override in ({"child_id": second["id"]}, {"assigned_parent_id": other_child["id"]}):
        response = client.post(TASKS, json=_task_payload(child, parent, **override))
        assert response.status_code in (400, 404, 422), response.text

    login_child(client)
    assert client.get(TASKS).status_code == 403
    assert client.post(TASKS, json=_task_payload(child, parent)).status_code == 403
    assert client.patch(f"{TASKS}/{task['id']}", json={"points": 0}).status_code == 403
    assert _submit(client, task).status_code == 403
    assert _remind(client, task).status_code == 204
    login_parent(client, second["id"], pin=SECOND_PARENT_PIN)
    assert [row["task"]["id"] for row in _json(client.get(DASHBOARD))["parent_tasks"]] == [other_task["id"]]
    assert _submit(client, task).status_code == 403
    assert _remind(client, task).status_code == 403

    login_parent(client)
    submission = _json(_submit(client, task, "Private completion note"), 201)
    assert _confirm(client, submission).status_code == 403
    login_parent(client, other_child["id"], pin=OTHER_CHILD_PIN)
    assert _remind(client, task).status_code in (403, 404)
    assert _confirm(client, submission).status_code in (403, 404)
    home = _json(client.get(HOME))
    assert [row["task"]["id"] for row in home["parent_tasks"]] == [other_task["id"]]
    assert home["parent_task_confirmations"] == []

    # Seed an unrelated household only inside the temporary test database.
    with client.app.state.session_factory() as db:
        family = Family(name="Unrelated test family")
        db.add(family)
        db.flush()
        outsider = Member(family_id=family.id, name="Outside helper", role="parent", pin_hash=hash_pin("3456"))
        db.add(outsider)
        db.flush()
        outsider_id = outsider.id
        db.commit()
    login_parent(client, outsider_id, pin="3456")
    assert _json(client.get(TASKS)) == []
    assert _json(client.get(DASHBOARD))["parent_tasks"] == []
    assert client.get(TASKS, params={"child_id": child["id"]}).status_code == 404
    assert client.patch(f"{TASKS}/{task['id']}", json={"points": 0}).status_code == 404
    assert _submit(client, task).status_code == 404
    cross_family = client.post(TASKS, json=_task_payload(child, parent))
    missing = client.post(TASKS, json=_task_payload(child, parent, child_id=-1))
    assert cross_family.status_code == missing.status_code == 400
    assert cross_family.json() == missing.json()

    assert _deposit(client, child, 1).status_code == 404
    login_child(client)
    assert _json(client.get(HOME))["balance"] == 0
    assert _deposit(client, child, 1).status_code == 403
    _json(_confirm(client, submission))
    login_parent(client, second["id"], pin=SECOND_PARENT_PIN)
    assert _deposit_balances(client) == []
    assert _deposit(client, child, 1).status_code == 409
    login_parent(client)
    assert _deposit(client, other_child, 1).status_code == 409
    assert [row["child_id"] for row in _deposit_balances(client)] == [child["id"]]


def test_legacy_parent_task_credits_are_not_depositable_again(client, household, clock):
    parent, child = household
    old_date = datetime(2026, 11, 2, 12, tzinfo=timezone.utc)
    clock(old_date)
    old_task = _create_task(client, child, parent, points=40, task_type="once")
    new_task = _create_task(client, child, parent, points=25, task_type="once")
    old_submission = _json(_submit(client, old_task), 201)
    new_submission = _json(_submit(client, new_task), 201)
    login_child(client)
    _json(_confirm(client, old_submission))
    with client.app.state.session_factory() as db:
        db.add(PointTransaction(
            family_id=db.get(Member, child["id"]).family_id,
            child_id=child["id"], delta=40, kind="parent_task",
            ref_type="parent_task_submission", ref_id=old_submission["id"],
            note="完成家长任务：旧任务", created_at=old_date,
        ))
        db.commit()
    login_parent(client)
    assert _deposit_balances(client) == []
    assert _deposit(client, child, 1).status_code == 409

    clock(datetime(2026, 11, 3, 12, tzinfo=timezone.utc))
    login_child(client)
    _json(_confirm(client, new_submission))
    login_parent(client)
    assert _deposit_balances(client)[0]["available_points"] == 25
    _json(_deposit(client, child, 10), 201)
    login_child(client)
    points = _json(client.get("/api/points"))
    assert points["balance"] == points["breakdown"]["parent_support"] == 50
    assert [(row["delta"], row["contributor_name"]) for row in points["transactions"]] == [
        (10, parent["name"]), (40, parent["name"]),
    ]
