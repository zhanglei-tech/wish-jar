import json
import sqlite3
from contextlib import closing
from pathlib import Path

from alembic import command
from alembic.config import Config


def test_task_scoring_migrates_empty_and_existing_databases(tmp_path, monkeypatch):
    backend = Path(__file__).resolve().parents[1]
    config = Config(str(backend / "alembic.ini"))
    config.set_main_option("script_location", str(backend / "alembic"))

    empty = tmp_path / "empty.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{empty}")
    command.upgrade(config, "20261210_010000")
    with closing(sqlite3.connect(empty)) as db:
        assert db.execute("SELECT version_num FROM alembic_version").fetchall() == [("20261210_010000",)]

    previous = tmp_path / "previous.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{previous}")
    command.upgrade(config, "20261201_010000")
    with closing(sqlite3.connect(previous)) as db:
        db.executescript("""
            PRAGMA foreign_keys=ON;
            INSERT INTO families VALUES (1, 'test', '2026-12-01');
            INSERT INTO members (id, family_id, name, role, avatar, pin_hash, approval_required, is_active, created_at)
              VALUES (1, 1, 'test', 'child', '', 'unused', 0, 1, '2026-12-01');
            INSERT INTO tasks (id, family_id, child_id, title, description, points, task_type,
                               requires_photo, active, created_at, streak_bonus_percent)
              VALUES (1, 1, 1, 'weekly', '', 27, 'weekly', 0, 1, '2026-12-01', 25),
                     (2, 1, 1, 'daily', '', 15, 'daily', 0, 1, '2026-12-01', 50);
            INSERT INTO submissions (id, task_id, child_id, submitted_by_id, status, note, period_key,
                                     submitted_at, review_note, points_awarded)
              VALUES (1, 1, 1, 1, 'approved', '', '2026-W49', '2026-12-04', '', 27);
            INSERT INTO point_transactions (family_id, child_id, delta, kind, ref_type, ref_id, note, created_at)
              VALUES (1, 1, 27, 'task', 'submission', 1, '', '2026-12-04');
        """)

    command.upgrade(config, "head")
    with closing(sqlite3.connect(previous)) as db:
        tasks = db.execute("SELECT points, streak_bonus_percent, scoring FROM tasks ORDER BY id").fetchall()
        assert [(points, bonus, json.loads(scoring)) for points, bonus, scoring in tasks] == [
            (27, 25, {"mode": "fixed"}), (15, 50, {"mode": "fixed"}),
        ]
        assert db.execute("SELECT points_awarded, scoring_tier, completed_at FROM submissions").fetchall() == [(27, None, None)]
        assert db.execute("SELECT SUM(delta) FROM point_transactions").fetchone() == (27,)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
