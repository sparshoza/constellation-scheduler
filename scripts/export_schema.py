"""Write schema.graphql from the GraphQL schema, with LF line endings.

python scripts/export_schema.py           write schema.graphql
python scripts/export_schema.py --print   print the schema to stdout instead
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "backend.settings")

import django  # noqa: E402

django.setup()

from strawberry.printer import print_schema  # noqa: E402

from backend.gql.schema import schema  # noqa: E402


def main(argv: list[str]) -> int:
    text = print_schema(schema).rstrip("\n") + "\n"
    if "--print" in argv:
        sys.stdout.buffer.write(text.encode("utf-8"))
    else:
        (ROOT / "schema.graphql").write_bytes(text.encode("utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
