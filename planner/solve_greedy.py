"""Greedy baseline: value first, scarcest first, earliest feasible opportunity."""

from __future__ import annotations

import time

from planner.conflicts import Placement
from planner.model import Assignment, Opportunity, SolveInput, SolveResult
from planner.params import MOVE_PENALTY, VALUE_SCALE


def _assignment(o: Opportunity) -> Assignment:
    return Assignment(o.order_id, o.id, o.sat_id, o.start_s, o.end_s, o.off_nadir_deg)


def solve_greedy(inp: SolveInput) -> SolveResult:
    t0 = time.perf_counter()
    placement = Placement()
    assignments: dict[str, Assignment] = {}
    by_id = {o.id: o for o in inp.orders}

    for order_id in sorted(inp.frozen):
        if order_id not in by_id:
            continue
        prev_id = inp.previous.get(order_id)
        match = next((o for o in inp.opportunities.get(order_id, []) if o.id == prev_id), None)
        if match is None:
            raise ValueError(
                f"frozen order {order_id}: previous opportunity {prev_id} is not in its "
                "opportunity list; frozen assignments must be supplied via keep"
            )
        placement.place(match)
        assignments[order_id] = _assignment(match)

    todo = [o for o in inp.orders if o.id not in assignments]
    todo.sort(key=lambda o: (-o.value, len(inp.opportunities.get(o.id, [])), o.id))
    for order in todo:
        for opp in sorted(inp.opportunities.get(order.id, []), key=lambda p: (p.start_s, p.id)):
            if placement.can_place(opp):
                placement.place(opp)
                assignments[order.id] = _assignment(opp)
                break

    value = sum(by_id[oid].value for oid in assignments)
    moves = sum(
        1
        for oid, prev_id in inp.previous.items()
        if oid not in inp.frozen
        and (oid not in assignments or assignments[oid].opportunity_id != prev_id)
    )
    return SolveResult(
        solver="GREEDY",
        status="FEASIBLE",
        assignments=assignments,
        value=value,
        objective=VALUE_SCALE * value - MOVE_PENALTY * moves,
        best_bound=None,
        solve_ms=(time.perf_counter() - t0) * 1000.0,
    )
