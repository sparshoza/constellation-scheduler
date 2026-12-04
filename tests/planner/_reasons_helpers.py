"""Shared builders for the reason tests: a fixed day, tiny instances, hand-made results."""

from __future__ import annotations

import math

from planner.explain import check_reason, decide
from planner.model import (
    AccessDiagnostics,
    Assignment,
    Decision,
    Fleet,
    FleetSat,
    Opportunity,
    OrderSpec,
    OrderState,
    PassRecord,
    SolveInput,
    SolveResult,
    Target,
)
from planner.params import COLLECTION_S

DAY0 = 1_796_256_000.0  # Thu 2026-12-03 00:00 UTC
NOW = DAY0 + 13 * 3600.0  # Thu 13:00 UTC

FLEET = Fleet(
    sats=tuple(FleetSat(f"SAT-{k:02d}", 90000 + k, f"TEST {k}", {}) for k in range(1, 13)),
    epoch_s=DAY0,
    source="test",
)


def at(h: int, m: int, s: float = 0.0, day: int = 0) -> float:
    return DAY0 + day * 86400.0 + h * 3600.0 + m * 60.0 + s


def _los(deg: float) -> tuple[float, float, float]:
    r = math.radians(deg)
    return (math.sin(r), 0.0, math.cos(r))


def opp(order_id, start, sat="SAT-07", k=0, deg=12.0, rev=0, look=0.0) -> Opportunity:
    return Opportunity(
        id=f"{order_id}-{k}",
        order_id=order_id,
        sat_id=sat,
        start_s=start,
        end_s=start + COLLECTION_S,
        off_nadir_deg=deg,
        los=_los(look),
        rev=rev,
    )


def order(oid, priority=3, max_off=30.0) -> OrderSpec:
    # The window starts at NOW, so reasons for plans at NOW are not clipped at the start.
    return OrderSpec(oid, oid, Target(0.0, 0.0), NOW, DAY0 + 3 * 86400.0, priority, max_off)


def make_inp(orders, opps, previous=None, frozen=None, now=NOW) -> SolveInput:
    by_order: dict[str, list[Opportunity]] = {o.id: [] for o in orders}
    for o in opps:
        by_order[o.order_id].append(o)
    return SolveInput(orders, by_order, previous or {}, frozen or set(), now)


def result_of(inp: SolveInput, chosen: list[Opportunity], solve_ms=1800.0) -> SolveResult:
    values = {o.id: o.value for o in inp.orders}
    assignments = {
        o.order_id: Assignment(o.order_id, o.id, o.sat_id, o.start_s, o.end_s, o.off_nadir_deg)
        for o in chosen
    }
    value = sum(values[k] for k in assignments)
    return SolveResult("CPSAT", "OPTIMAL", assignments, value, 2 * value, 2.0 * value, solve_ms)


def lit(opps: list[Opportunity]) -> AccessDiagnostics:
    """One sunlit pass per opportunity."""
    return AccessDiagnostics(
        tuple(
            PassRecord(o.sat_id, o.start_s, o.end_s, o.off_nadir_deg, (o.start_s,), (o.start_s,))
            for o in opps
        )
    )


def dark(n: int, start: float = DAY0) -> AccessDiagnostics:
    return AccessDiagnostics(
        tuple(
            PassRecord("SAT-01", start + 6000.0 * k, start + 6000.0 * k + 60.0, 20.0, (start,), ())
            for k in range(n)
        )
    )


def diags_for(inp: SolveInput, **overrides: AccessDiagnostics) -> dict[str, AccessDiagnostics]:
    out = {o.id: lit(inp.opportunities.get(o.id, [])) for o in inp.orders}
    out.update(overrides)
    return out


def run(inp, states, chosen, diags=None) -> tuple[dict[str, Decision], SolveResult]:
    res = result_of(inp, chosen)
    diags = diags if diags is not None else diags_for(inp)
    out = decide(inp, states, res, diags, FLEET)
    for d in out.values():
        assert check_reason(d, inp, res, diags) == [], d
    return out, res


def submitted(*ids: str) -> dict[str, OrderState]:
    return {i: OrderState(i, "SUBMITTED", None, None) for i in ids}
