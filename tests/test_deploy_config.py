"""Deploy settings that the code relies on."""

from __future__ import annotations

import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

# Vercel Hobby, fluid compute: default and maximum function duration are both 300 s
# (vercel.com/docs/functions/configuring-functions/duration, read 2026-12-04).
HOBBY_MAX_DURATION_S = 300


def test_function_has_an_explicit_max_duration_within_the_hobby_limit():
    config = json.loads((REPO / "vercel.json").read_text(encoding="utf-8"))
    fn = config["functions"]["api/index.py"]
    # The daily cron runs in the same function and builds a preset (about 13 s locally).
    assert 60 <= fn["maxDuration"] <= HOBBY_MAX_DURATION_S
