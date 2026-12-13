from pathlib import Path
import shutil
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture()
def version_project(tmp_path):
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    shutil.copyfile(ROOT / "scripts" / "sync_version.py", scripts / "sync_version.py")
    (tmp_path / "VERSION.txt").write_text("0.0.1\n", encoding="utf-8")
    return tmp_path


def run_sync(project):
    return subprocess.run(
        [sys.executable, "-I", str(project / "scripts" / "sync_version.py")],
        cwd=project / "scripts",
        capture_output=True,
        text=True,
    )


def test_sync_uses_first_changelog_version_from_any_working_directory(version_project):
    (version_project / "CHANGELOG").write_text(
        "# 更新记录\n\n"
        "## [1.8.0] - 2026-12-13\n\n"
        "### Changed\n\n- 更新版本读取。\n\n"
        "## [1.7.0] - 2026-12-12\n",
        encoding="utf-8",
    )

    result = run_sync(version_project)

    assert result.returncode == 0, result.stderr
    assert (version_project / "VERSION.txt").read_text(encoding="utf-8") == "1.8.0\n"

    repeated = run_sync(version_project)
    assert repeated.returncode == 0, repeated.stderr
    assert (version_project / "VERSION.txt").read_text(encoding="utf-8") == "1.8.0\n"


@pytest.mark.parametrize(
    "header",
    [
        "# 没有版本记录",
        "## [latest] - 2026-12-13",
        "## [1.8] - 2026-12-13",
        "## [01.8.0] - 2026-12-13",
        "## [1.8.0] - 日期待定",
    ],
)
def test_invalid_latest_version_preserves_version_file(version_project, header):
    # A malformed first record must fail instead of selecting an older release.
    older = "\n## [1.7.0] - 2026-12-12\n" if header.startswith("## [") else ""
    (version_project / "CHANGELOG").write_text(header + older, encoding="utf-8")

    result = run_sync(version_project)

    assert result.returncode != 0
    assert "CHANGELOG 首条版本记录" in result.stderr
    assert (version_project / "VERSION.txt").read_text(encoding="utf-8") == "0.0.1\n"
