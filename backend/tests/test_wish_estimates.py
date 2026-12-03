from datetime import date, timedelta

import pytest
from sqlalchemy.orm import Session

from app import services
from app.models import Member, PointTransaction
from app.timeutils import local_date_start_utc
from test_mvp import child_id, setup


@pytest.mark.parametrize(
    ("is_long_term", "days_ago", "expected"),
    [
        (True, (0, 1), None),
        (True, (0, 1, 2), 75),
        (True, (1, 2, 3), 75),
        (True, (1, 2, 4), 100),
        (True, (1, 2, 3, 31), 750),
        (True, (0, 1, 2, 30), 750),
        (False, (0, 1, 2, 14), 350),
    ],
)
def test_estimate_uses_available_calendar_days(client, monkeypatch, is_long_term, days_ago, expected):
    setup(client)
    cid = child_id(client)
    today = date(2026, 12, 3)
    monkeypatch.setattr(services, "local_today", lambda settings: today)
    settings = client.app.state.settings

    with Session(client.app.state.engine) as db:
        child = db.get(Member, cid)
        for days in days_ago:
            earned_at = local_date_start_utc(today - timedelta(days=days), settings)
            db.add_all(
                PointTransaction(
                    family_id=child.family_id,
                    child_id=cid,
                    delta=points,
                    kind=kind,
                    created_at=earned_at,
                )
                for points, kind in ((30, "task"), (10, "streak_bonus"), (100, "parent_task"))
            )
        db.flush()

        assert services.estimate_days(db, cid, 3000, is_long_term, settings) == expected
