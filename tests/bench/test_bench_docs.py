import copy

from bench import chart
from bench.run import render_docs

HW = {
    "cpu": "Test CPU A",
    "physical_cores": 4,
    "logical_cores": 8,
    "ram_gb": 16.0,
    "os": "TestOS",
    "python": "3.12.3",
    "ortools": "9.15",
    "command": "uv run python bench/run.py --sizes 100",
}


def _row(orders, *, bound, status="FEASIBLE", value=100, greedy=100):
    gap = None if bound is None else 0.01
    return {
        "orders": orders,
        "workers": 8,
        "time_limit_s": 30.0,
        "repeats": 3,
        "access_s": 1.0,
        "greedy_s": 0.1,
        "greedy_value": greedy,
        "greedy_scheduled": 10,
        "cpsat_s": 40.0,
        "cpsat_status": status,
        "cpsat_statuses": [status] * 3,
        "cpsat_fallbacks": [bound is None] * 3,
        "cpsat_value": value,
        "cpsat_scheduled": 10,
        "objective": 200,
        "best_bound": bound,
        "gap": gap,
        "opportunities": 500,
        "peak_mem_mb": 100,
    }


def _data(rows):
    return {
        "date": "2026-12-03",
        "anchor_utc": "2026-12-03 08:00 UTC",
        "snapshot": "snapshot",
        "params": {"seed": 7, "time_limit_s": 30.0, "repeats": 3, "horizon_h": 72, "workers": 8},
        "hardware": HW,
        "rows": rows,
        "demo": None,
    }


def _phases(cpu="Test CPU A"):
    return {
        "orders": 1000,
        "seed": 7,
        "time_limit_s": 30.0,
        "workers": 8,
        "opportunities": 500,
        "conflict_pairs": 900,
        "greedy_s": 0.1,
        "conflict_pairs_s": 11.0,
        "cpsat_total_s": 47.0,
        "command": "uv run python bench/phases.py --size 1000",
        "date": "2026-12-03",
        "hardware": {**HW, "cpu": cpu},
    }


def test_fallback_row_is_not_presented_as_a_cpsat_solution():
    text = render_docs(_data([_row(100, bound=200.0), _row(5000, bound=None)]))
    lines = {
        line.split("|")[1].strip(): line
        for line in text.splitlines()
        if line[:3] == "| 1" or line[:3] == "| 5"
    }
    assert "fallback" in lines["5,000"].lower()
    assert "fallback" not in lines["100"].lower()
    assert "found no solution" in text
    assert "\u2014" not in text


def test_legacy_row_without_fallback_list_is_derived_from_missing_bound():
    row = _row(5000, bound=None)
    del row["cpsat_fallbacks"]
    assert "fallback" in render_docs(_data([row])).lower()


def test_phases_section_carries_its_own_hardware_stamp():
    text = render_docs(_data([_row(100, bound=200.0)]), phases=_phases())
    section = text.split("## Where CP-SAT time goes")[1].split("## Chart")[0]
    assert "Test CPU A" in section
    assert "2026-12-03" in section
    assert "different machine" not in section


def test_phases_from_other_hardware_is_flagged():
    text = render_docs(_data([_row(100, bound=200.0)]), phases=_phases(cpu="Other CPU B"))
    section = text.split("## Where CP-SAT time goes")[1].split("## Chart")[0]
    assert "Other CPU B" in section
    assert "different machine" in section


def test_phases_without_a_hardware_stamp_is_left_out():
    legacy = copy.deepcopy(_phases())
    del legacy["hardware"]
    text = render_docs(_data([_row(100, bound=200.0)]), phases=legacy)
    assert "Where CP-SAT time goes" not in text


def test_chart_renders_without_dashes_or_nan():
    svg = chart.render({"rows": [_row(100, bound=200.0), _row(5000, bound=None)]})
    assert "nan" not in svg.lower()
    assert "\u2014" not in svg


def test_write_docs_includes_phases_file_when_present(tmp_path):
    import json

    from bench.run import write_docs

    (tmp_path / "benchmarks_phases.json").write_text(json.dumps(_phases()), encoding="utf-8")
    write_docs(_data([_row(100, bound=200.0)]), tmp_path)
    text = (tmp_path / "benchmarks.md").read_text(encoding="utf-8")
    assert "Where CP-SAT time goes" in text
    assert "Test CPU A" in text
    assert (tmp_path / "benchmarks.svg").exists()


def test_write_docs_without_phases_file_omits_section(tmp_path):
    from bench.run import write_docs

    write_docs(_data([_row(100, bound=200.0)]), tmp_path)
    assert "Where CP-SAT time goes" not in (tmp_path / "benchmarks.md").read_text(encoding="utf-8")
