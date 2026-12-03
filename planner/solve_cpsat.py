"""CP-SAT scheduler: maximise value, penalise moves, then fill any slot left free."""

from __future__ import annotations

import math
import os
import time

from ortools.sat.python import cp_model

from planner.conflicts import Placement, conflict_pairs
from planner.model import Assignment, Opportunity, SolveInput, SolveResult
from planner.params import LIVE_TIME_LIMIT_S, MAX_PER_REV, MOVE_PENALTY, SOLVER_SEED, VALUE_SCALE
from planner.solve_greedy import solve_greedy


def resolve_workers(workers: int | None) -> int:
    """Explicit value, else SOLVER_WORKERS, else 1 on Vercel (one vCPU), else 8."""
    if workers is not None:
        return workers
    env = os.environ.get("SOLVER_WORKERS")
    if env:
        return int(env)
    return 1 if os.environ.get("VERCEL") else 8


def _assignment(o: Opportunity) -> Assignment:
    return Assignment(o.order_id, o.id, o.sat_id, o.start_s, o.end_s, o.off_nadir_deg)


def _moves(inp: SolveInput, assignments: dict[str, Assignment]) -> int:
    return sum(
        1
        for oid, prev_id in inp.previous.items()
        if oid not in inp.frozen
        and (oid not in assignments or assignments[oid].opportunity_id != prev_id)
    )


def solve_cpsat(
    inp: SolveInput, time_limit_s: float = LIVE_TIME_LIMIT_S, workers: int | None = None
) -> SolveResult:
    t0 = time.perf_counter()
    by_id = {o.id: o for o in inp.orders}
    # Greedy validates the frozen set (it raises if a frozen opportunity is missing) and its
    # assignment is the search hint and the fallback when the time limit finds nothing.
    greedy = solve_greedy(inp)

    opps: list[Opportunity] = [
        o for order in inp.orders for o in inp.opportunities.get(order.id, [])
    ]
    model = cp_model.CpModel()
    x = [model.NewBoolVar(f"x{k}") for k in range(len(opps))]
    index = {o.id: k for k, o in enumerate(opps)}

    per_order: dict[str, list[int]] = {}
    per_rev: dict[tuple[str, int], list[int]] = {}
    for k, o in enumerate(opps):
        per_order.setdefault(o.order_id, []).append(k)
        per_rev.setdefault((o.sat_id, o.rev), []).append(k)
    for ks in per_order.values():
        if len(ks) > 1:
            model.AddAtMostOne(x[k] for k in ks)
    for i, j in conflict_pairs(opps):
        model.AddBoolOr([x[i].Not(), x[j].Not()])
    for ks in per_rev.values():
        if len(ks) > MAX_PER_REV:
            model.Add(sum(x[k] for k in ks) <= MAX_PER_REV)

    for oid in inp.frozen:
        if oid in by_id:
            model.Add(x[index[inp.previous[oid]]] == 1)

    # moved = 1 - x[previous]. An order whose previous opportunity is gone, or that is not in
    # this solve at all, is a constant move (the same count the greedy objective uses).
    move_terms = []
    gone = 0
    for oid, prev_id in inp.previous.items():
        if oid in inp.frozen:
            continue
        if oid not in by_id:
            gone += 1
            continue
        k = index.get(prev_id)
        if k is None or opps[k].order_id != oid:
            gone += 1
        else:
            move_terms.append(1 - x[k])
    model.Maximize(
        VALUE_SCALE * sum(by_id[o.order_id].value * x[k] for k, o in enumerate(opps))
        - MOVE_PENALTY * (sum(move_terms) + gone)
    )

    hinted = {a.opportunity_id for a in greedy.assignments.values()}
    for k, o in enumerate(opps):
        model.AddHint(x[k], int(o.id in hinted))

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = max(time_limit_s, 0.0)
    solver.parameters.num_workers = resolve_workers(workers)
    solver.parameters.random_seed = SOLVER_SEED
    # Measured on 300-order instances: with one worker the default linear relaxation leaves a
    # gap near 10 % after 5 s; level 2 proves optimality in well under a second.
    solver.parameters.linearization_level = 2
    code = solver.Solve(model)

    if code in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        chosen = [o for k, o in enumerate(opps) if solver.BooleanValue(x[k])]
        assignments = {o.order_id: _assignment(o) for o in chosen}
        status = "OPTIMAL" if code == cp_model.OPTIMAL else "FEASIBLE"
    elif code == cp_model.UNKNOWN:
        assignments = dict(greedy.assignments)
        status = "FEASIBLE"
    else:
        raise RuntimeError(f"CP-SAT returned {solver.StatusName(code)}")

    # Fill pass: in greedy order, place any unassigned order on its earliest free opportunity.
    placement = Placement()
    known = {o.id: o for o in opps}
    for a in assignments.values():
        placement.place(known[a.opportunity_id])
    todo = [o for o in inp.orders if o.id not in assignments]
    todo.sort(key=lambda o: (-o.value, len(inp.opportunities.get(o.id, [])), o.id))
    filled = 0
    for order in todo:
        for o in sorted(inp.opportunities.get(order.id, []), key=lambda p: (p.start_s, p.id)):
            if placement.can_place(o):
                placement.place(o)
                assignments[order.id] = _assignment(o)
                filled += 1
                break
    if filled:
        status = "FEASIBLE"

    value = sum(by_id[oid].value for oid in assignments)
    # Without a solution CP-SAT's bound is not meaningful (it can sit below the hint's objective).
    bound = solver.BestObjectiveBound() if code != cp_model.UNKNOWN else math.nan
    return SolveResult(
        solver="CPSAT",
        status=status,
        assignments=assignments,
        value=value,
        objective=VALUE_SCALE * value - MOVE_PENALTY * _moves(inp, assignments),
        best_bound=bound if math.isfinite(bound) else None,
        solve_ms=(time.perf_counter() - t0) * 1000.0,
    )


__all__ = ["resolve_workers", "solve_cpsat"]
