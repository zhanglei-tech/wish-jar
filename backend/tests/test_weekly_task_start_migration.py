import sqlite3
from contextlib import closing
from pathlib import Path

from alembic import command
from alembic.config import Config


def test_weekly_start_migration_defaults_preserve_history_and_reverse(tmp_path, monkeypatch):
    backend = Path(__file__).resolve().parents[1]
    config = Config(str(backend / "alembic.ini"))
    config.set_main_option("script_location", str(backend / "alembic"))
    empty = tmp_path / "empty.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{empty}")
    command.upgrade(config, "20261213_020000")
    with closing(sqlite3.connect(empty)) as db:
        assert db.execute("SELECT version_num FROM alembic_version").fetchone() == ("20261213_020000",)
        columns = {row[1] for row in db.execute("PRAGMA table_info(tasks)")}
        assert {"weekly_start_day", "weekly_start_time"} <= columns
    command.downgrade(config, "base")
    command.upgrade(config, "head")

    previous = tmp_path / "previous.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{previous}")
    command.upgrade(config, "20261213_010000")
    with closing(sqlite3.connect(previous)) as db:
        db.executescript("""
            PRAGMA foreign_keys=ON;
            INSERT INTO families VALUES (1, 'test', '2026-12-01');
            INSERT INTO members (id, family_id, name, role, avatar, pin_hash, approval_required, is_active, created_at)
              VALUES (1, 1, 'test', 'child', '', 'unused', 0, 1, '2026-12-01');
            INSERT INTO tasks (id, family_id, child_id, title, description, points, task_type,
                               requires_photo, active, created_at)
              VALUES (1, 1, 1, 'weekly', '', 30, 'weekly', 0, 1, '2026-12-01'),
                     (2, 1, 1, 'daily', '', 15, 'daily', 0, 1, '2026-12-01');
            INSERT INTO submissions (id, task_id, child_id, submitted_by_id, status, note, period_key,
                                     submitted_at, review_note, points_awarded)
              VALUES (1, 1, 1, 1, 'approved', '', '2026-W49', '2026-12-04', '', 30);
            INSERT INTO point_transactions (family_id, child_id, delta, kind, ref_type, ref_id, note, created_at)
              VALUES (1, 1, 30, 'task', 'submission', 1, '', '2026-12-04');
        """)
    command.upgrade(config, "20261213_020000")
    with closing(sqlite3.connect(previous)) as db:
        assert db.execute("SELECT weekly_start_day, weekly_start_time FROM tasks ORDER BY id").fetchall() == [
            (1, "00:00"), (1, "00:00"),
        ]
        assert db.execute("SELECT points_awarded, period_key FROM submissions").fetchall() == [(30, "2026-W49")]
        assert db.execute("SELECT SUM(delta) FROM point_transactions").fetchone() == (30,)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    command.downgrade(config, "20261213_010000")
    with closing(sqlite3.connect(previous)) as db:
        columns = {row[1] for row in db.execute("PRAGMA table_info(tasks)")}
        assert "weekly_start_day" not in columns
        assert "weekly_start_time" not in columns
        assert db.execute("SELECT points_awarded FROM submissions").fetchall() == [(30,)]
        assert db.execute("SELECT SUM(delta) FROM point_transactions").fetchone() == (30,)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    command.upgrade(config, "head")
