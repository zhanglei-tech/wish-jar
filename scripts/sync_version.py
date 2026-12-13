"""Sync VERSION.txt from the latest CHANGELOG entry."""

from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    changelog = (ROOT / "CHANGELOG").read_text(encoding="utf-8")
    header = next(
        (line for line in changelog.splitlines() if line.startswith("## [")),
        "",
    )
    match = re.fullmatch(
        r"## \[((?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*))\]"
        r" - [0-9]{4}-[0-9]{2}-[0-9]{2}",
        header,
    )
    if match is None:
        raise SystemExit("CHANGELOG 首条版本记录须使用 ## [X.Y.Z] - YYYY-MM-DD 格式")

    version_file = ROOT / "VERSION.txt"
    version_file.write_text(f"{match.group(1)}\n", encoding="utf-8")


if __name__ == "__main__":
    main()
