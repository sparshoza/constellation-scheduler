"""Fail if any text file under the given paths contains an em dash (U+2014)."""

from __future__ import annotations

import sys
from pathlib import Path

EM_DASH = "\u2014"
SKIP_DIRS = {"node_modules", "__pycache__", ".venv", "dist", ".git"}


def _files(path: Path):
    if path.is_file():
        yield path
    elif path.is_dir():
        for child in sorted(path.rglob("*")):
            if child.is_file() and not SKIP_DIRS.intersection(child.parts):
                yield child


def main(paths: list[str]) -> int:
    failures = 0
    for raw in paths:
        for file in _files(Path(raw)):
            try:
                text = file.read_bytes().decode("utf-8")
            except UnicodeDecodeError:
                continue
            if "\x00" in text:
                continue
            for number, line in enumerate(text.splitlines(), start=1):
                if EM_DASH in line:
                    print(f"{file}:{number}: em dash")
                    failures += 1
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
