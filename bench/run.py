"""Solver benchmarks: greedy versus CP-SAT on seeded synthetic orders over real public orbits.

Example:
    uv run python bench/run.py --sizes 100 1000 5000 --seed 7 --time-limit 30 --repeats 3 --demo
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import statistics
import sys
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import ortools  # noqa: E402

from bench import chart  # noqa: E402
from planner import access, orbits, scenario  # noqa: E402
from planner.model import SolveInput  # noqa: E402
from planner.params import (  # noqa: E402
    BENCH_TIME_LIMIT_S,
    COARSE_STEP_S,
    HORIZON_H,
    LIVE_TIME_LIMIT_S,
    SOLVER_SEED,
)
from planner.solve_cpsat import solve_cpsat  # noqa: E402
from planner.solve_greedy import solve_greedy  # noqa: E402

DEMO_ORDERS = 150
DEMO_WORKERS = 1


def _cpu_model() -> str:
    try:
        import winreg

        key = winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0"
        )
        return str(winreg.QueryValueEx(key, "ProcessorNameString")[0]).strip()
    except Exception:
        pass
    try:
        for line in Path("/proc/cpuinfo").read_text(encoding="utf-8").splitlines():
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or "unknown"


def _physical_cores() -> int | None:
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            kernel32 = ctypes.windll.kernel32
            size = wintypes.DWORD(0)
            kernel32.GetLogicalProcessorInformation(None, ctypes.byref(size))
            buf = ctypes.create_string_buffer(size.value)
            if not kernel32.GetLogicalProcessorInformation(buf, ctypes.byref(size)):
                return None
            # 32-byte records on 64-bit Windows: mask (8), relationship (4), padding, union (16).
            count = 0
            for off in range(0, size.value, 32):
                if int.from_bytes(buf.raw[off + 8 : off + 12], "little") == 0:
                    count += 1
            return count or None
        except Exception:
            return None
    try:
        pairs = set()
        phys = core = None
        for line in Path("/proc/cpuinfo").read_text(encoding="utf-8").splitlines() + [""]:
            if line.startswith("physical id"):
                phys = line.split(":")[1].strip()
            elif line.startswith("core id"):
                core = line.split(":")[1].strip()
            elif not line.strip() and core is not None:
                pairs.add((phys, core))
                phys = core = None
        return len(pairs) or None
    except OSError:
        return None


def _ram_gb() -> float | None:
    if sys.platform == "win32":
        try:
            import ctypes

            class Mem(ctypes.Structure):
                _fields_ = [
                    ("length", ctypes.c_ulong),
                    ("load", ctypes.c_ulong),
                    ("total", ctypes.c_ulonglong),
                    ("avail", ctypes.c_ulonglong),
                    ("total_page", ctypes.c_ulonglong),
                    ("avail_page", ctypes.c_ulonglong),
                    ("total_virtual", ctypes.c_ulonglong),
                    ("avail_virtual", ctypes.c_ulonglong),
                    ("ext", ctypes.c_ulonglong),
                ]

            m = Mem()
            m.length = ctypes.sizeof(Mem)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            return round(m.total / 2**30, 1)
        except Exception:
            return None
    try:
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            if line.startswith("MemTotal"):
                return round(int(line.split()[1]) / 2**20, 1)
    except OSError:
        pass
    return None


def _peak_mem_mb() -> float | None:
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            class Counters(ctypes.Structure):
                _fields_ = [
                    ("cb", wintypes.DWORD),
                    ("faults", wintypes.DWORD),
                    ("peak_ws", ctypes.c_size_t),
                    ("ws", ctypes.c_size_t),
                    ("a", ctypes.c_size_t),
                    ("b", ctypes.c_size_t),
                    ("c", ctypes.c_size_t),
                    ("d", ctypes.c_size_t),
                    ("pagefile", ctypes.c_size_t),
                    ("peak_pagefile", ctypes.c_size_t),
                ]

            c = Counters()
            c.cb = ctypes.sizeof(Counters)
            k32 = ctypes.windll.kernel32
            k32.GetCurrentProcess.restype = wintypes.HANDLE
            ctypes.windll.psapi.GetProcessMemoryInfo.argtypes = [
                wintypes.HANDLE,
                ctypes.POINTER(Counters),
                wintypes.DWORD,
            ]
            ctypes.windll.psapi.GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(c), c.cb)
            return round(c.peak_ws / 2**20)
        except Exception:
            return None
    try:
        import resource

        return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024)
    except Exception:
        return None


def hardware(command: str) -> dict:
    return {
        "cpu": _cpu_model(),
        "physical_cores": _physical_cores(),
        "logical_cores": os.cpu_count(),
        "ram_gb": _ram_gb(),
        "os": platform.platform(),
        "python": platform.python_version(),
        "ortools": ortools.__version__,
        "command": command,
    }


def _median(values: list[float | None]) -> float | None:
    vals = [v for v in values if v is not None]
    return statistics.median(vals) if vals else None


def bench_size(
    n: int, seed: int, time_limit: float, workers: int, repeats: int, fleet, eph, anchor: float
) -> dict:
    orders = scenario.generate_orders(seed, n, anchor, HORIZON_H)
    horizon = (anchor, anchor + HORIZON_H * 3600.0)
    runs = []
    for _ in range(repeats):
        t = time.perf_counter()
        opps, _diags = access.access_for_orders(orders, fleet, eph, horizon)
        access_s = time.perf_counter() - t
        inp = SolveInput(orders=orders, opportunities=opps, previous={}, frozen=set(), now_s=anchor)
        t = time.perf_counter()
        greedy = solve_greedy(inp)
        greedy_s = time.perf_counter() - t
        t = time.perf_counter()
        cp = solve_cpsat(inp, time_limit_s=time_limit, workers=workers)
        cpsat_s = time.perf_counter() - t
        gap = None
        if cp.best_bound is not None and cp.best_bound > 0 and cp.objective is not None:
            gap = (cp.best_bound - cp.objective) / cp.best_bound
        runs.append(
            {
                "access_s": access_s,
                "greedy_s": greedy_s,
                "greedy_value": greedy.value,
                "greedy_scheduled": len(greedy.assignments),
                "cpsat_s": cpsat_s,
                "cpsat_status": cp.status,
                "cpsat_value": cp.value,
                "cpsat_scheduled": len(cp.assignments),
                "objective": cp.objective,
                "best_bound": cp.best_bound,
                # solve_cpsat reports no bound only when CP-SAT returned no solution and the
                # greedy hint was returned instead (status is then still "FEASIBLE").
                "cpsat_fallback": cp.best_bound is None,
                "gap": gap,
                "opportunities": sum(len(v) for v in opps.values()),
            }
        )
        print(f"  n={n} workers={workers}: {runs[-1]}", flush=True)
    row = {"orders": n, "workers": workers, "time_limit_s": time_limit, "repeats": repeats}
    for key in runs[0]:
        if key in ("cpsat_status", "cpsat_fallback"):
            continue
        row[key] = _median([r[key] for r in runs])
    row["cpsat_status"] = Counter(r["cpsat_status"] for r in runs).most_common(1)[0][0]
    row["cpsat_statuses"] = [r["cpsat_status"] for r in runs]
    row["cpsat_fallbacks"] = [r["cpsat_fallback"] for r in runs]
    row["peak_mem_mb"] = _peak_mem_mb()
    return row


def _pct(gap: float | None) -> str:
    return "n/a" if gap is None else f"{gap * 100:.2f}%"


FALLBACK_LABEL = "no CP-SAT solution, greedy fallback"


def fallback_runs(row: dict) -> tuple[int, int]:
    """(repeats that fell back to the greedy hint, repeats). Old results files have no list:
    a missing median bound means no repeat had one."""
    flags = row.get("cpsat_fallbacks")
    if flags is None:
        n = int(row.get("repeats", 1))
        return (n if row.get("best_bound") is None else 0), n
    return sum(1 for f in flags if f), len(flags)


def _status_cell(r: dict) -> str:
    bad, n = fallback_runs(r)
    if bad == 0:
        return r["cpsat_status"]
    which = "" if bad == n else f" in {bad} of {n} repeats"
    return f"{FALLBACK_LABEL}{which}"


def render_docs(data: dict, phases: dict | None = None) -> str:
    hw = data["hardware"]
    p = data["params"]
    lines = [
        "# Benchmarks",
        "",
        "Greedy baseline versus CP-SAT on synthetic orders on real public orbits. "
        "Every number on this page comes from `bench/run.py`.",
        "",
        "## Method",
        "",
        f"- Orbits: the committed orbit snapshot ({data['snapshot']}).",
        f"- Orders: seeded synthetic orders (seed {p['seed']}) with clustered targets, so "
        f"satellites contend for the same passes. Horizon {p['horizon_h']} hours from "
        f"{data['anchor_utc']}.",
        "- Each size is run once per repeat; the table shows the median of "
        f"{p['repeats']} repeats.",
        "- Access is the visibility computation for every order against the propagated fleet, "
        "measured separately and not part of any solver time.",
        "- Greedy is the wall time of the greedy solver alone.",
        "- CP-SAT is the wall time of the whole `solve_cpsat` call, not only the search: the "
        "greedy hint, building the pairwise conflict list in Python (quadratic in the "
        "candidates that share a satellite), loading and presolving the model, the search, and "
        "the final fill pass. Only the search is bounded by the time limit, so this time can "
        "far exceed it.",
        f"- CP-SAT time limit {p['time_limit_s']:g} s. Gap is (best bound minus objective) divided "
        "by best bound, in scaled objective units; n/a when no bound is available.",
        "- Value is the sum of priority values of the scheduled orders (priority 1 to 5 is worth "
        "1, 2, 4, 7, 10).",
        "",
        "## Results",
        "",
        "| Orders | Workers | Access (s) | Greedy (s) | Greedy value | CP-SAT (s) | CP-SAT value "
        "| Status | Gap | Scheduled (greedy / CP-SAT) | Process peak memory so far (MB) |",
        "| ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | ---: | ---: | ---: |",
    ]
    for r in data["rows"]:
        lines.append(_row_md(r))
    if data.get("demo"):
        lines += [
            "",
            "## Demo size, one worker",
            "",
            "The live function has one vCPU, so the demo size is also measured with one worker and "
            f"the live time limit ({data['demo']['time_limit_s']:g} s).",
            "",
            "| Orders | Workers | Access (s) | Greedy (s) | Greedy value | CP-SAT (s) "
            "| CP-SAT value | Status | Gap | Scheduled (greedy / CP-SAT) "
            "| Process peak memory so far (MB) |",
            "| ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | ---: | ---: | ---: |",
            _row_md(data["demo"]),
        ]
    for r in data["rows"]:
        bad, n = fallback_runs(r)
        if bad:
            lines += [
                "",
                f"At {r['orders']:,} orders CP-SAT found no solution within its limit in {bad} of "
                f"{n} repeats, so `solve_cpsat` returned the greedy hint (reported status "
                "FEASIBLE, no bound). The CP-SAT value in that row is the greedy value, not a "
                "CP-SAT result.",
            ]
    for r in data["rows"]:
        if r["cpsat_s"] > 2 * p["time_limit_s"]:
            lines += [
                "",
                f"At {r['orders']:,} orders CP-SAT took a median of {r['cpsat_s']:.0f} s against a "
                f"{p['time_limit_s']:g} s limit, because only the search is bounded by the limit "
                f"(see the timing notes above). "
                + f"The model has about {r['opportunities']:,.0f} candidate placements; "
                "a candidate cap (`--max-candidates`) is not implemented, and the inputs were "
                "not reduced to improve these numbers."
                + (
                    " Peak process memory reached "
                    f"{r['peak_mem_mb']:,.0f} MB of {hw['ram_gb']} GB RAM, so repeat times "
                    "varied widely and memory pressure was not ruled out as a cause."
                    if r["orders"] >= 5000 and r.get("peak_mem_mb")
                    else ""
                ),
            ]
    if phases and phases.get("hardware"):
        ph = phases
        ph_hw = ph["hardware"]
        stamp = (
            f"Measured on {ph_hw['cpu']} ({ph_hw.get('physical_cores') or 'unknown'} physical, "
            f"{ph_hw['logical_cores']} logical cores, {ph_hw.get('ram_gb') or 'unknown'} GB RAM), "
            f"{ph_hw['os']}, Python {ph_hw['python']}, OR-Tools {ph_hw['ortools']}, "
            f"on {ph['date']}."
        )
        if ph_hw["cpu"] != hw["cpu"]:
            stamp += (
                f" This is a different machine from the one in the Hardware section "
                f"({hw['cpu']}); do not compare the two directly."
            )
        lines += [
            "",
            f"## Where CP-SAT time goes ({ph['orders']:,} orders)",
            "",
            f"One run with {ph['workers']} workers and a {ph['time_limit_s']:g} s limit "
            f"(`{ph['command']}`). {stamp} The model has {ph['opportunities']:,} candidate "
            f"placements and {ph['conflict_pairs']:,} conflict pairs. Building the conflict pairs "
            f"alone took {ph['conflict_pairs_s']:.1f} s and greedy {ph['greedy_s']:.2f} s; the "
            f"whole `solve_cpsat` call took {ph['cpsat_total_s']:.1f} s. The rest is model "
            "loading, presolve and the search itself. Timings vary between runs.",
        ]
    lines += [
        "",
        "## Chart",
        "",
        "![Value scheduled and solve time, CP-SAT versus greedy](benchmarks.svg)",
        "",
        "## Hardware",
        "",
        f"- CPU: {hw['cpu']}",
        f"- Cores: {hw['physical_cores'] or 'unknown'} physical, {hw['logical_cores']} logical",
        f"- RAM: {hw['ram_gb'] or 'unknown'} GB",
        f"- OS: {hw['os']}",
        f"- Python {hw['python']}, OR-Tools {hw['ortools']}",
        f"- Date: {data['date']}",
        "",
        "## Command",
        "",
        "```",
        hw["command"],
        "```",
        "",
        "Raw output is written to `bench/results/` (not committed).",
        "",
    ]
    return "\n".join(lines)


def _row_md(r: dict) -> str:
    mem = "n/a" if r.get("peak_mem_mb") is None else f"{r['peak_mem_mb']:,.0f}"
    return (
        f"| {r['orders']:,} | {r['workers']} | {r['access_s']:.2f} | {r['greedy_s']:.3f} "
        f"| {r['greedy_value']:,.0f} | {r['cpsat_s']:.2f} | {r['cpsat_value']:,.0f} "
        f"| {_status_cell(r)} | {_pct(r['gap'])} "
        f"| {r['greedy_scheduled']:,.0f} / {r['cpsat_scheduled']:,.0f} | {mem} |"
    )


def write_docs(data: dict, docs: Path) -> None:
    """Write benchmarks.svg and benchmarks.md into docs, merging docs/benchmarks_phases.json
    (stamped with its own hardware) when it exists."""
    docs.mkdir(exist_ok=True)
    chart.write_svg(data, docs / "benchmarks.svg")
    phases_path = docs / "benchmarks_phases.json"
    phases = json.loads(phases_path.read_text(encoding="utf-8")) if phases_path.exists() else None
    (docs / "benchmarks.md").write_text(render_docs(data, phases), encoding="utf-8", newline="\n")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--sizes", type=int, nargs="+", default=[100, 1000, 5000])
    ap.add_argument("--seed", type=int, default=SOLVER_SEED)
    ap.add_argument("--time-limit", type=float, default=BENCH_TIME_LIMIT_S)
    ap.add_argument("--repeats", type=int, default=3)
    ap.add_argument("--workers", type=int, default=None, help="default: logical cores")
    ap.add_argument("--demo", action="store_true", help="add the 150-order, 1-worker, 5 s row")
    ap.add_argument("--out", default=str(ROOT / "bench" / "results"))
    ap.add_argument("--no-docs", action="store_true", help="do not rewrite docs/")
    args = ap.parse_args(argv)

    workers = args.workers or os.cpu_count() or 1
    command = "uv run python bench/run.py " + " ".join(argv if argv is not None else sys.argv[1:])
    started = time.perf_counter()

    fleet = orbits.load_fixture_fleet()
    anchor = float(int(fleet.epoch_s // 3600) * 3600)
    t = time.perf_counter()
    eph = orbits.propagate(fleet, anchor, anchor + HORIZON_H * 3600.0, COARSE_STEP_S)
    eph_s = time.perf_counter() - t
    print(f"ephemeris {eph_s:.2f}s, anchor {anchor}", flush=True)

    rows = [
        bench_size(n, args.seed, args.time_limit, workers, args.repeats, fleet, eph, anchor)
        for n in args.sizes
    ]
    demo = None
    if args.demo:
        demo = bench_size(
            DEMO_ORDERS,
            args.seed,
            LIVE_TIME_LIMIT_S,
            DEMO_WORKERS,
            args.repeats,
            fleet,
            eph,
            anchor,
        )

    now = datetime.now(UTC)
    data = {
        "date": now.strftime("%Y-%m-%d"),
        "anchor_utc": datetime.fromtimestamp(anchor, UTC).strftime("%Y-%m-%d %H:%M UTC"),
        "snapshot": fleet.source,
        "params": {
            "seed": args.seed,
            "time_limit_s": args.time_limit,
            "repeats": args.repeats,
            "horizon_h": HORIZON_H,
            "workers": workers,
        },
        "ephemeris_s": eph_s,
        "hardware": hardware(command),
        "rows": rows,
        "demo": demo,
        "total_run_s": time.perf_counter() - started,
    }
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{now.strftime('%Y%m%dT%H%M%SZ')}.json"
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    print(f"wrote {path}", flush=True)

    if not args.no_docs:
        write_docs(data, ROOT / "docs")
        print("wrote docs/benchmarks.md and docs/benchmarks.svg", flush=True)


if __name__ == "__main__":
    main()
