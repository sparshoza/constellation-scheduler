"""Dry run: could we take this order now? A pure what-if that persists nothing (spec 7.9).

The candidate is added as a SUBMITTED order to the current state and planned exactly as a real
run would be (same pipeline, solver and limits), so the answer is honest. The current plan is
the hint through each order's previous slot. moved and bumped list the other orders that this
run would move or reject although they were placed before; when the saved plan is stale these
include changes a run without the candidate would also make.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from planner import access, pipeline
from planner.model import (
    AccessDiagnostics,
    Assignment,
    Ephemeris,
    Fleet,
    Opportunity,
    OrderSpec,
    OrderState,
    Reason,
)
from planner.params import LIVE_TIME_LIMIT_S

Verdict = Literal["YES", "YES_WITH_MOVES", "NO"]


@dataclass(frozen=True)
class DryRunAnswer:
    verdict: Verdict
    assignment: Assignment | None
    moved: list[str]
    bumped: list[str]
    reason: Reason


def can_we_take(
    candidate: OrderSpec,
    orders: list[OrderSpec],
    states: dict[str, OrderState],
    opps: dict[str, list[Opportunity]],
    diags: dict[str, AccessDiagnostics],
    fleet: Fleet,
    eph: Ephemeris,
    now_s: float,
    horizon_end_s: float | None = None,
    time_limit_s: float = LIVE_TIME_LIMIT_S,
) -> DryRunAnswer:
    """YES with the slot, YES_WITH_MOVES with the slot and the orders moved or bumped, or NO
    with the candidate's rejection reason. Inputs are not modified."""
    if any(o.id == candidate.id for o in orders) or candidate.id in states:
        raise ValueError(f"order {candidate.id} already exists")
    end = pipeline.default_horizon_end(now_s) if horizon_end_s is None else horizon_end_s
    c_opps, c_diag = access.order_access(candidate, fleet, eph, (now_s, end))
    out = pipeline.plan(
        [*orders, candidate],
        {**states, candidate.id: OrderState(candidate.id, "SUBMITTED", None, None)},
        {**opps, candidate.id: c_opps},
        {**diags, candidate.id: c_diag},
        fleet,
        now_s,
        time_limit_s=time_limit_s,
        horizon_end_s=end,
    )
    decision = out.decisions[candidate.id]
    if decision.status != "SCHEDULED":
        return DryRunAnswer("NO", None, [], [], decision.reason)

    moved: list[str] = []
    bumped: list[str] = []
    for oid, d in out.decisions.items():
        prev = states.get(oid)
        if oid == candidate.id or prev is None or prev.status not in ("SCHEDULED", "MOVED"):
            continue
        if d.status == "MOVED" and d.changed:
            moved.append(oid)
        elif d.status == "REJECTED":
            bumped.append(oid)
    verdict: Verdict = "YES_WITH_MOVES" if moved or bumped else "YES"
    return DryRunAnswer(
        verdict, out.cpsat.assignments[candidate.id], sorted(moved), sorted(bumped), decision.reason
    )


__all__ = ["DryRunAnswer", "Verdict", "can_we_take"]
