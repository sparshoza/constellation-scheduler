"""One plan run: window access, solve with greedy and CP-SAT, then decide every order.

This is the call a plan run makes. Order statuses come from the CP-SAT result only; greedy runs
on the same input as the comparison plan and never sets a status (spec 7.7).
"""

from __future__ import annotations

import time
from dataclasses import dataclass

from planner import access, explain
from planner.model import (
    AccessDiagnostics,
    Decision,
    Fleet,
    Opportunity,
    OrderSpec,
    OrderState,
    SolveInput,
    SolveResult,
)
from planner.params import (
    FROZEN_WINDOW_S,
    HORIZON_H,
    LIVE_BUILD_BUDGET_S,
    LIVE_MAX_OPPORTUNITIES,
    LIVE_MAX_PAIR_CANDIDATES,
    LIVE_TIME_LIMIT_S,
)
from planner.solve_cpsat import solve_cpsat
from planner.solve_greedy import solve_greedy

_PLACED = ("SCHEDULED", "MOVED")


@dataclass(frozen=True)
class PlanOutcome:
    cpsat: SolveResult
    greedy: SolveResult
    decisions: dict[str, Decision]
    summary: str


def default_horizon_end(now_s: float) -> float:
    return now_s + HORIZON_H * 3600.0


def solve_input(
    orders: list[OrderSpec],
    states: dict[str, OrderState],
    opps: dict[str, list[Opportunity]],
    diags: dict[str, AccessDiagnostics],
    now_s: float,
    horizon_end_s: float | None = None,
) -> tuple[SolveInput, dict[str, AccessDiagnostics]]:
    """The solver input and the windowed diagnostics for a plan at now.

    REJECTED orders are left out (REJECTED is final). previous is each placed order's slot from
    its state. An order is frozen when its previous slot starts before now + FROZEN_WINDOW_S,
    which includes collections already in the past, so they are never moved or bumped. opps must
    be the stored, unwindowed opportunities: a placed order whose previous slot is missing from
    them raises ValueError. Opportunities and diagnostics are
    windowed by one access.as_of call, keeping the frozen slots. Inputs are not modified.
    """
    end = default_horizon_end(now_s) if horizon_end_s is None else horizon_end_s
    live = [o for o in orders if _status(states, o.id) != "REJECTED"]
    missing = [o.id for o in live if o.id not in diags]
    if missing:
        raise ValueError(f"no access computed for {', '.join(missing)}")

    previous: dict[str, str] = {}
    frozen: set[str] = set()
    for o in live:
        state = states.get(o.id)
        if state is None or state.status not in _PLACED or state.opportunity_id is None:
            continue
        previous[o.id] = state.opportunity_id
        slot = next((p for p in opps.get(o.id, []) if p.id == state.opportunity_id), None)
        if slot is None:
            raise ValueError(
                f"{o.id}: previous opportunity {state.opportunity_id} is not in its stored "
                "opportunities (pass the unwindowed opportunities the plan was made from)"
            )
        if slot.start_s < now_s + FROZEN_WINDOW_S:
            frozen.add(o.id)

    ids = {o.id for o in live}
    w_opps, w_diags = access.as_of(
        {k: v for k, v in opps.items() if k in ids},
        {k: v for k, v in diags.items() if k in ids},
        now_s,
        end,
        keep={oid: previous[oid] for oid in frozen},
    )
    inp = SolveInput(
        orders=live,
        opportunities=w_opps,
        previous=previous,
        frozen=frozen,
        now_s=now_s,
        horizon_end_s=end,
    )
    return inp, w_diags


def _status(states: dict[str, OrderState], order_id: str) -> str:
    state = states.get(order_id)
    return state.status if state is not None else "SUBMITTED"


def plan(
    orders: list[OrderSpec],
    states: dict[str, OrderState],
    opps: dict[str, list[Opportunity]],
    diags: dict[str, AccessDiagnostics],
    fleet: Fleet,
    now_s: float,
    time_limit_s: float = LIVE_TIME_LIMIT_S,
    horizon_end_s: float | None = None,
    defer_past_horizon: bool | None = None,
    build_budget_s: float = LIVE_BUILD_BUDGET_S,
) -> PlanOutcome:
    """Plan every order at now over [now, horizon end] (default now + HORIZON_H).

    Decisions cover every order in orders: an order without a state counts as SUBMITTED, a
    REJECTED one passes through unchanged. States for ids not in orders are ignored. The
    summary counts the orders in the solve (REJECTED ones excluded). defer_past_horizon is
    passed to explain.decide (None: params.DEFER_ORDERS_PAST_HORIZON).

    Live size limits apply (LIVE_MAX_OPPORTUNITIES, LIVE_MAX_PAIR_CANDIDATES), and the CP-SAT
    model is built only if this call has used less than build_budget_s so far; otherwise the
    CP-SAT plan is the greedy fallback with status TOO_LARGE and the summary says so.
    """
    started = time.perf_counter()
    inp, w_diags = solve_input(orders, states, opps, diags, now_s, horizon_end_s)
    greedy = solve_greedy(inp)
    cpsat = solve_cpsat(
        inp,
        time_limit_s=time_limit_s,
        max_opportunities=LIVE_MAX_OPPORTUNITIES,
        max_pair_candidates=LIVE_MAX_PAIR_CANDIDATES,
        build_deadline_s=started + build_budget_s,
    )
    ids = {o.id for o in orders}
    decisions = explain.decide(
        inp,
        {k: v for k, v in states.items() if k in ids},
        cpsat,
        w_diags,
        fleet,
        defer_past_horizon=defer_past_horizon,
    )
    return PlanOutcome(
        cpsat=cpsat,
        greedy=greedy,
        decisions=decisions,
        summary=explain.summary(cpsat, decisions, len(inp.orders)),
    )


__all__ = ["PlanOutcome", "default_horizon_end", "plan", "solve_input"]
