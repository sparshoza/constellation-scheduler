import json
from pathlib import Path

from bench.run import main


def test_bench_runs_small(tmp_path: Path):
    main(
        [
            "--sizes",
            "20",
            "--time-limit",
            "2",
            "--repeats",
            "1",
            "--out",
            str(tmp_path),
            "--no-docs",
        ]
    )
    files = list(tmp_path.glob("*.json"))
    assert len(files) == 1
    data = json.loads(files[0].read_text(encoding="utf-8"))
    row = data["rows"][0]
    for key in ("access_s", "greedy_value", "cpsat_value", "cpsat_status", "gap"):
        assert key in row
    assert row["cpsat_value"] >= row["greedy_value"]
    assert "cpu" in data["hardware"] and data["hardware"]["command"]
