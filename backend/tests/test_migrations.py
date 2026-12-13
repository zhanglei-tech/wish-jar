import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory


BACKEND = Path(__file__).resolve().parents[1]


def _config() -> Config:
    config = Config(str(BACKEND / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND / "alembic"))
    return config


SCRIPTS = ScriptDirectory.from_config(_config())
REVISIONS = list(reversed(list(SCRIPTS.walk_revisions())))


def _snapshot(database: Path) -> list[str]:
    with closing(sqlite3.connect(database)) as db:
        return list(db.iterdump())


def _assert_revision(database: Path, revision: str | None) -> None:
    with closing(sqlite3.connect(database)) as db:
        expected = [(revision,)] if revision is not None else []
        assert db.execute("SELECT version_num FROM alembic_version").fetchall() == expected
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []


def test_empty_database_upgrades_to_head_and_is_idempotent(tmp_path, monkeypatch):
    assert len(SCRIPTS.get_heads()) == 1, "Migrations must have a single head"
    database = tmp_path / "empty.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{database}")
    config = _config()

    command.upgrade(config, "head")
    _assert_revision(database, SCRIPTS.get_current_head())
    snapshot = _snapshot(database)
    command.upgrade(config, "head")
    assert _snapshot(database) == snapshot


@pytest.mark.parametrize("revision", REVISIONS, ids=lambda revision: revision.revision)
def test_each_migration_upgrade_and_downgrade(revision, tmp_path, monkeypatch):
    assert revision.down_revision is None or isinstance(revision.down_revision, str), (
        "Migrations must form a linear chain"
    )
    database = tmp_path / "migration.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{database}")
    config = _config()
    previous = revision.down_revision or "base"

    command.upgrade(config, previous)
    command.upgrade(config, revision.revision)
    _assert_revision(database, revision.revision)
    snapshot = _snapshot(database)

    try:
        command.downgrade(config, previous)
    except NotImplementedError as error:
        # Project convention requires irreversible migrations to explicitly refuse
        # downgrade. The refusal must leave both data and revision untouched.
        assert _snapshot(database) == snapshot
        print(f"{revision.revision}: downgrade explicitly refused, database preserved ({error})")
    else:
        _assert_revision(database, revision.down_revision)
        command.upgrade(config, revision.revision)
        _assert_revision(database, revision.revision)

    # Exercise later migrations even when this revision blocks downgrade.
    command.upgrade(config, "head")
    _assert_revision(database, SCRIPTS.get_current_head())
