"""CP-SAT scheduler: maximise value, penalise moves, then fill any slot left free."""

from __future__ import annotations

import math
import os
import time

from ortools.sat.python import cp_model

from planner.conflicts import Placement, conflict_pairs, pair_candidates
from planner.model import Assignment, Opportunity, OrderSpec, SolveInput, SolveResult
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


def _greedy_order(inp: SolveInput) -> list[OrderSpec]:
    return sorted(inp.orders, key=lambda o: (-o.value, len(inp.opportunities.get(o.id, [])), o.id))


def _own_previous(inp: SolveInput, order_id: str, known: dict[str, Opportunity]):
    o = known.get(inp.previous.get(order_id, ""))
    return o if o is not None and o.order_id == order_id else None


def _seed(assignments: dict[str, Assignment], known: dict[str, Opportunity]) -> Placement:
    placement = Placement()
    for a in assignments.values():
        placement.place(known[a.opportunity_id])
    return placement


def _fill(
    inp: SolveInput,
    assignments: dict[str, Assignment],
    placement: Placement,
    known: dict[str, Opportunity],
) -> int:
    """Place unassigned orders in greedy order: previous slot if free, else earliest free slot.

    Trying the previous slot first keeps a time-limited result from reporting a move that a
    free previous slot would have avoided. Returns the number of orders placed.
    """
    filled = 0
    for order in _greedy_order(inp):
        if order.id in assignments:
            continue
        prev = _own_previous(inp, order.id, known)
        options = [prev] if prev is not None else []
        options += sorted(inp.opportunities.get(order.id, []), key=lambda p: (p.start_s, p.id))
        for o in options:
            if placement.can_place(o):
                placement.place(o)
                assignments[order.id] = _assignment(o)
                filled += 1
                break
    return filled


def _objective(inp: SolveInput, by_id: dict[str, OrderSpec], assignments) -> int:
    value = sum(by_id[oid].value for oid in assignments)
    return VALUE_SCALE * value - MOVE_PENALTY * _moves(inp, assignments)


def _fallback(
    inp: SolveInput,
    greedy: SolveResult,
    by_id: dict[str, OrderSpec],
    known: dict[str, Opportunity],
) -> dict[str, Assignment]:
    """Best of two schedules when the solver returns no solution.

    (a) the greedy hint plus the fill pass, so the result never scores below greedy;
    (b) frozen slots, then every other previous slot in greedy order while it still fits, then
    the fill pass, so running out of time does not move orders whose slots are still free.
    The higher objective wins; ties go to (b).
    """
    a = dict(greedy.assignments)
    _fill(inp, a, _seed(a, known), known)

    b: dict[str, Assignment] = {}
    placement = Placement()
    for oid in sorted(inp.frozen):
        if oid in by_id:
            o = known[inp.previous[oid]]
            placement.place(o)
            b[oid] = _assignment(o)
    for order in _greedy_order(inp):
        prev = _own_previous(inp, order.id, known)
        if order.id not in b and prev is not None and placement.can_place(prev):
            placement.place(prev)
            b[order.id] = _assignment(prev)
    _fill(inp, b, placement, known)

    return a if _objective(inp, by_id, a) > _objective(inp, by_id, b) else b


def _too_large(
    opps: list[Opportunity],
    max_opportunities: int | None,
    max_pair_candidates: int | None,
    build_deadline_s: float | None,
) -> bool:
    if max_opportunities is not None and len(opps) > max_opportunities:
        return True
    if build_deadline_s is not None and time.perf_counter() >= build_deadline_s:
        return True
    return max_pair_candidates is not None and pair_candidates(opps) > max_pair_candidates


def solve_cpsat(
    inp: SolveInput,
    time_limit_s: float = LIVE_TIME_LIMIT_S,
    workers: int | None = None,
    max_opportunities: int | None = None,
    max_pair_candidates: int | None = None,
    build_deadline_s: float | None = None,
) -> SolveResult:
    """Schedule with CP-SAT, then fill any slot left free.

    The time limit bounds only the search. To bound the whole call, a live caller passes size
    limits and a build deadline (a time.perf_counter() value): when the problem has more
    opportunities or candidate conflict pairs than allowed, or the deadline has passed before
    the model is built, no model is built and the result is the greedy fallback with status
    TOO_LARGE. Benchmarks pass none of them.

    Determinism: with workers=1 and the fixed seed a solve is reproducible. Multi-worker solves
    are not bit-reproducible when the time limit is reached, since workers race; use workers=1
    where identical output matters (tests, benchmarks that compare runs).
    """
    t0 = time.perf_counter()
    by_id = {o.id: o for o in inp.orders}
    # Greedy validates the frozen set (it raises if a frozen opportunity is missing) and its
    # assignment is the search hint and the fallback when the time limit finds nothing.
    greedy = solve_greedy(inp)

    opps: list[Opportunity] = [
        o for order in inp.orders for o in inp.opportunities.get(order.id, [])
    ]
    if _too_large(opps, max_opportunities, max_pair_candidates, build_deadline_s):
        known = {o.id: o for o in opps}
        assignments = _fallback(inp, greedy, by_id, known)
        return SolveResult(
            solver="CPSAT",
            status="TOO_LARGE",
            assignments=assignments,
            value=sum(by_id[oid].value for oid in assignments),
            objective=_objective(inp, by_id, assignments),
            best_bound=None,
            solve_ms=(time.perf_counter() - t0) * 1000.0,
        )
    model = cp_model.CpModel()
    x = [model.NewBoolVar(f"x{k}") for k in range(len(opps))]
    index = {o.id: k for k, o in enumerate(opps)}
    known = {o.id: o for o in opps}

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
        # Fill pass: a time-limited solution may leave an order out while a slot is free.
        if _fill(inp, assignments, _seed(assignments, known), known):
            status = "FEASIBLE"
    elif code == cp_model.UNKNOWN:
        assignments = _fallback(inp, greedy, by_id, known)
        status = "FEASIBLE"
    else:
        raise RuntimeError(f"CP-SAT returned {solver.StatusName(code)}")

    value = sum(by_id[oid].value for oid in assignments)
    # Without a solution CP-SAT's bound is not meaningful (it can sit below the hint's objective).
    bound = solver.BestObjectiveBound() if code != cp_model.UNKNOWN else math.nan
    return SolveResult(
        solver="CPSAT",
        status=status,
        assignments=assignments,
        value=value,
        objective=_objective(inp, by_id, assignments),
        best_bound=bound if math.isfinite(bound) else None,
        solve_ms=(time.perf_counter() - t0) * 1000.0,
    )


__all__ = ["resolve_workers", "solve_cpsat"]
