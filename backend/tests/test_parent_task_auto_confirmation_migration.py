import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config


def test_parent_task_auto_confirmation_preserves_history_and_blocks_downgrade(tmp_path, monkeypatch):
    backend = Path(__file__).resolve().parents[1]
    config = Config(str(backend / "alembic.ini"))
    config.set_main_option("script_location", str(backend / "alembic"))
    database = tmp_path / "previous.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{database}")
    command.upgrade(config, "20261213_020000")

    with closing(sqlite3.connect(database)) as db:
        db.executescript("""
            PRAGMA foreign_keys=ON;
            INSERT INTO families VALUES (1, 'test', '2026-12-01');
            INSERT INTO members (id, family_id, name, role, avatar, pin_hash, approval_required, is_active, created_at)
              VALUES (1, 1, 'parent', 'parent', '', 'unused', 0, 1, '2026-12-01'),
                     (2, 1, 'child', 'child', '', 'unused', 1, 1, '2026-12-01');
            INSERT INTO parent_tasks (id, family_id, child_id, assigned_parent_id, title, description,
                                     points, task_type, active_weekdays, active, created_at)
              VALUES (1, 1, 2, 1, 'parent history', '', 18, 'daily', '1,2,3,4,5,6,7', 1, '2026-12-01');
            INSERT INTO parent_task_submissions (id, task_id, child_id, assigned_parent_id, task_title,
                                                points, note, period_key, submitted_at, confirmed_at, confirmed_by_id)
              VALUES (1, 1, 2, 1, 'pending history', 18, 'pending note', '2026-12-01', '2026-12-01 10:00:00', NULL, NULL),
                     (2, 1, 2, 1, 'confirmed history', 18, 'confirmed note', '2026-12-02', '2026-12-02 10:00:00', '2026-12-02 11:00:00', 2),
                     (3, 1, 2, 1, 'credited history', 18, 'credited note', '2026-12-03', '2026-12-03 10:00:00', '2026-12-03 11:00:00', 2);
            INSERT INTO point_transactions (family_id, child_id, delta, kind, ref_type, ref_id, note, created_at)
              VALUES (1, 2, 18, 'parent_task', 'parent_task_submission', 3, 'legacy credit', '2026-12-03');
        """)
        db.row_factory = sqlite3.Row
        expected_submissions = [dict(row) for row in db.execute("SELECT * FROM parent_task_submissions ORDER BY id")]
        expected_submissions[0]["confirmed_at"] = expected_submissions[0]["submitted_at"]
        original_transactions = [dict(row) for row in db.execute("SELECT * FROM point_transactions ORDER BY id")]

    command.upgrade(config, "20261213_030000")
    command.upgrade(config, "20261213_030000")

    with closing(sqlite3.connect(database)) as db:
        db.row_factory = sqlite3.Row
        assert db.execute("SELECT version_num FROM alembic_version").fetchone()[0] == "20261213_030000"
        assert [dict(row) for row in db.execute("SELECT * FROM parent_task_submissions ORDER BY id")] == expected_submissions
        assert [dict(row) for row in db.execute("SELECT * FROM point_transactions ORDER BY id")] == original_transactions
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []

    with pytest.raises(NotImplementedError, match="cannot be reversed"):
        command.downgrade(config, "20261213_020000")

    with closing(sqlite3.connect(database)) as db:
        db.row_factory = sqlite3.Row
        assert db.execute("SELECT version_num FROM alembic_version").fetchone()[0] == "20261213_030000"
        assert [dict(row) for row in db.execute("SELECT * FROM parent_task_submissions ORDER BY id")] == expected_submissions
        assert [dict(row) for row in db.execute("SELECT * FROM point_transactions ORDER BY id")] == original_transactions
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
