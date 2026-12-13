import sqlite3
from contextlib import closing
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory


def _config() -> Config:
    backend = Path(__file__).resolve().parents[1]
    config = Config(str(backend / "alembic.ini"))
    config.set_main_option("script_location", str(backend / "alembic"))
    return config


def test_soft_delete_migration_preserves_existing_history_and_is_reversible(tmp_path, monkeypatch):
    config = _config()
    empty_database = tmp_path / "empty.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{empty_database}")
    command.upgrade(config, "head")
    with closing(sqlite3.connect(empty_database)) as db:
        assert db.execute("SELECT version_num FROM alembic_version").fetchone() == (
            ScriptDirectory.from_config(config).get_current_head(),
        )
        assert "deleted_at" in {row[1] for row in db.execute("PRAGMA table_info(tasks)")}
        assert "deleted_at" in {row[1] for row in db.execute("PRAGMA table_info(parent_tasks)")}

    database = tmp_path / "existing.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{database}")
    command.upgrade(config, "20261210_010000")

    with closing(sqlite3.connect(database)) as db:
        db.executescript("""
            PRAGMA foreign_keys=ON;
            INSERT INTO families VALUES (1, 'test', '2026-12-01');
            INSERT INTO members (id, family_id, name, role, avatar, pin_hash, approval_required, is_active, created_at)
              VALUES (1, 1, 'test', 'child', '', 'unused', 0, 1, '2026-12-01');
            INSERT INTO tasks (id, family_id, child_id, title, description, points, task_type,
                               requires_photo, active, created_at)
              VALUES (1, 1, 1, 'ordinary history', '', 12, 'daily', 0, 1, '2026-12-01');
            INSERT INTO parent_tasks (id, family_id, child_id, assigned_parent_id, title, description,
                                     points, task_type, active_weekdays, active, created_at)
              VALUES (1, 1, 1, 1, 'parent history', '', 18, 'once', '1,2,3,4,5,6,7', 1, '2026-12-01');
            INSERT INTO submissions (id, task_id, child_id, submitted_by_id, status, note, period_key,
                                     submitted_at, review_note, points_awarded)
              VALUES (1, 1, 1, 1, 'approved', '', '2026-12-01', '2026-12-01', '', 12);
            INSERT INTO parent_task_submissions (id, task_id, child_id, assigned_parent_id, task_title,
                                                points, note, period_key, submitted_at)
              VALUES (1, 1, 1, 1, 'parent history', 18, '', 'once', '2026-12-01');
            INSERT INTO point_transactions (family_id, child_id, delta, kind, ref_type, ref_id, note, created_at)
              VALUES (1, 1, 12, 'task', 'submission', 1, '', '2026-12-01');
        """)

    command.upgrade(config, "head")
    with closing(sqlite3.connect(database)) as db:
        task_columns = {row[1] for row in db.execute("PRAGMA table_info(tasks)")}
        parent_columns = {row[1] for row in db.execute("PRAGMA table_info(parent_tasks)")}
        assert "deleted_at" in task_columns
        assert "deleted_at" in parent_columns
        assert db.execute("SELECT title FROM tasks WHERE id=1").fetchone() == ("ordinary history",)
        assert db.execute("SELECT task_title FROM parent_task_submissions WHERE id=1").fetchone() == ("parent history",)
        assert db.execute("SELECT confirmed_at FROM parent_task_submissions WHERE id=1").fetchone() == ("2026-12-01",)
        assert db.execute("SELECT SUM(delta) FROM point_transactions").fetchone() == (12,)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []

    rollback_database = tmp_path / "rollback.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{rollback_database}")
    command.upgrade(config, "20261213_020000")
    command.downgrade(config, "20261210_010000")
    with closing(sqlite3.connect(rollback_database)) as db:
        assert "deleted_at" not in {row[1] for row in db.execute("PRAGMA table_info(tasks)")}
        assert "deleted_at" not in {row[1] for row in db.execute("PRAGMA table_info(parent_tasks)")}
