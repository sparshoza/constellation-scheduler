"""Where CP-SAT wall time goes for one size: writes docs/benchmarks_phases.json.

Example: uv run python bench/phases.py --size 1000 --seed 7 --time-limit 30
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bench.run import hardware  # noqa: E402
from planner import access, orbits, scenario  # noqa: E402
from planner.conflicts import conflict_pairs  # noqa: E402
from planner.model import SolveInput  # noqa: E402
from planner.params import COARSE_STEP_S, HORIZON_H  # noqa: E402
from planner.solve_cpsat import solve_cpsat  # noqa: E402
from planner.solve_greedy import solve_greedy  # noqa: E402


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--size", type=int, default=1000)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--time-limit", type=float, default=30.0)
    ap.add_argument("--out", default=str(ROOT / "docs" / "benchmarks_phases.json"))
    args = ap.parse_args(argv)

    fleet = orbits.load_fixture_fleet()
    anchor = float(int(fleet.epoch_s // 3600) * 3600)
    eph = orbits.propagate(fleet, anchor, anchor + HORIZON_H * 3600.0, COARSE_STEP_S)
    orders = scenario.generate_orders(args.seed, args.size, anchor, HORIZON_H)
    opps, _ = access.access_for_orders(orders, fleet, eph, (anchor, anchor + HORIZON_H * 3600.0))
    inp = SolveInput(orders=orders, opportunities=opps, previous={}, frozen=set(), now_s=anchor)
    flat = [o for order in orders for o in opps[order.id]]

    t = time.perf_counter()
    solve_greedy(inp)
    greedy_s = time.perf_counter() - t
    t = time.perf_counter()
    pairs = conflict_pairs(flat)
    conflict_s = time.perf_counter() - t
    workers = os.cpu_count() or 1
    t = time.perf_counter()
    solve_cpsat(inp, time_limit_s=args.time_limit, workers=workers)
    total_s = time.perf_counter() - t
    data = {
        "orders": args.size,
        "seed": args.seed,
        "time_limit_s": args.time_limit,
        "workers": workers,
        "opportunities": len(flat),
        "conflict_pairs": len(pairs),
        "greedy_s": greedy_s,
        "conflict_pairs_s": conflict_s,
        "cpsat_total_s": total_s,
        "date": datetime.now(UTC).strftime("%Y-%m-%d"),
        "hardware": hardware("uv run python bench/phases.py " + " ".join(argv or sys.argv[1:])),
        "command": "uv run python bench/phases.py " + " ".join(argv or sys.argv[1:]),
    }
    Path(args.out).write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(data, indent=2))


if __name__ == "__main__":
    main()
