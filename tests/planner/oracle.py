"""Full-window reason oracle: is each sentence true of the order's whole stored window?

Independent of planner.explain on purpose. It reads the sentence, not the facts: a sentence with
no clip phrase claims the order's full stored window; a sentence that names a start time ("from
Fri 01:00 UTC") or the plan horizon end claims only that interval, and the named times must be
the interval the plan actually covered, [max(window start, now), min(window end, horizon end)].
Each claim is then checked against the unwindowed opportunities and pass records, with the same
slot rule as access.as_of: a start s is in [a, b] when s >= a and s + COLLECTION_S <= b.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime

from planner.conflicts import in_conflict
from planner.model import AccessDiagnostics, Decision, Opportunity, OrderSpec
from planner.params import COLLECTION_S, MAX_PER_REV

_DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_FROM_TIME = re.compile(r"from (Mon|Tue|Wed|Thu|Fri|Sat|Sun) \d\d:\d\d UTC")


def clock(t: float) -> str:
    """ "Fri 01:00 UTC", written here without the planner's helper."""
    dt = datetime.fromtimestamp(t, UTC)
    return f"{_DAYS[dt.weekday()]} {dt.hour:02d}:{dt.minute:02d} UTC"


@dataclass(frozen=True)
class PlanContext:
    """The plan a reason was issued in: its clock, its horizon end and what it placed."""

    now_s: float
    horizon_end_s: float
    placed: dict[str, Opportunity]  # order id -> its assigned opportunity


def _inside(s: float, a: float, b: float) -> bool:
    return s >= a and s + COLLECTION_S <= b


def _blocked(p: Opportunity, order_id: str, ctx: PlanContext) -> bool:
    others = [q for oid, q in ctx.placed.items() if oid != order_id]
    if any(in_conflict(p, q) for q in others):
        return True
    on_rev = {q.order_id for q in others if (q.sat_id, q.rev) == (p.sat_id, p.rev)}
    return len(on_rev) >= MAX_PER_REV


def _claimed(text: str, order: OrderSpec, ctx: PlanContext) -> tuple[float, float, list[str]]:
    """The interval the sentence claims, and problems with how it names the interval."""
    errs: list[str] = []
    planned_a = max(order.window_start_s, ctx.now_s)
    planned_b = min(order.window_end_s, ctx.horizon_end_s)
    a, b = order.window_start_s, order.window_end_s
    if _FROM_TIME.search(text):
        if f"from {clock(planned_a)}" not in text:
            errs.append(f"interval: names a start other than {clock(planned_a)}")
        a = planned_a
    if "horizon" in text:
        if clock(ctx.horizon_end_s) not in text:
            errs.append(f"interval: names a horizon end other than {clock(ctx.horizon_end_s)}")
        b = ctx.horizon_end_s
    if a < planned_a:
        errs.append(f"interval: claims from the window start, but the plan began at {planned_a}")
    if b > planned_b:
        errs.append(f"interval: claims to the window end, but the plan ended at {planned_b}")
    return a, b, errs


def problems(
    d: Decision,
    order: OrderSpec,
    opps: list[Opportunity],
    diag: AccessDiagnostics,
    ctx: PlanContext,
) -> list[str]:
    """What is false about d's reason over the order's full stored window (empty: all true).

    opps and diag are the order's stored, unwindowed opportunities and pass records.
    """
    r = d.reason
    if r is None:
        return ["no reason"]
    code, text = r.code, r.text
    ws, we = order.window_start_s, order.window_end_s

    if code in ("SCHEDULED", "FROZEN", "MOVED_BY_ORDER", "MOVED_PLAN"):
        p = next((q for q in opps if q.id == d.opportunity_id), None)
        if p is None:
            return [f"{code}: slot {d.opportunity_id} is not one of the order's opportunities"]
        if p.start_s < ws or p.end_s > we:
            return [f"{code}: slot {p.id} is outside the window"]
        return []

    if code == "PAST_HORIZON":
        errs = []
        if d.status != "SUBMITTED" or d.opportunity_id is not None:
            errs.append(f"PAST_HORIZON on a {d.status} order")
        if not we > ctx.horizon_end_s:
            errs.append("PAST_HORIZON but the window ends inside the horizon")
        if clock(ctx.horizon_end_s) not in text:
            errs.append(f"PAST_HORIZON does not name the horizon end {clock(ctx.horizon_end_s)}")
        return errs

    a, b, errs = _claimed(text, order, ctx)
    own = [p for p in opps if _inside(p.start_s, a, b)]
    candidates = [s for ps in diag.passes for s in ps.candidate_starts if _inside(s, a, b)]
    sunlit = [s for ps in diag.passes for s in ps.daylight_starts if _inside(s, a, b)]

    if code == "REJECTED_NO_ACCESS":
        if candidates or own:
            errs.append(f"NO_ACCESS: {len(candidates)} collection starts in the claimed interval")
    elif code == "REJECTED_DARK":
        if not candidates:
            errs.append("DARK: no pass at all in the claimed interval")
        if sunlit or own:
            errs.append(f"DARK: {len(own)} sunlit slots in the claimed interval")
    elif code == "REJECTED_TAKEN":
        n = len(own)
        said = "the only slot" if n == 1 else f"all {n} slots"
        if n == 0 or said not in text:
            errs.append(f"TAKEN: the claimed interval has {n} slots; text {text!r}")
        free = [p.id for p in own if not _blocked(p, d.order_id, ctx)]
        if free:
            errs.append(f"TAKEN: {len(free)} slots in the claimed interval are free")
    elif code == "BUMPED":
        prev = next((p for p in opps if p.id == r.facts.get("previous_opportunity_id")), None)
        if prev is None or not _blocked(prev, d.order_id, ctx):
            errs.append("BUMPED: the old slot is not held by another order")
        free = [p.id for p in own if not _blocked(p, d.order_id, ctx)]
        if free:
            errs.append(f"BUMPED: {len(free)} other slots in the claimed interval are free")
    else:
        errs.append(f"unknown reason code {code}")
    return errs


def check_all(
    decisions: dict[str, Decision],
    orders: list[OrderSpec],
    opps: dict[str, list[Opportunity]],
    diags: dict[str, AccessDiagnostics],
    ctx: PlanContext,
) -> dict[str, list[str]]:
    """Problems per order id, only for orders that have some."""
    by_id = {o.id: o for o in orders}
    out = {}
    for oid, d in decisions.items():
        errs = problems(d, by_id[oid], opps[oid], diags[oid], ctx)
        if errs:
            out[oid] = errs
    return out


def context(now_s: float, horizon_end_s: float, assignments, opps) -> PlanContext:
    """A PlanContext from a result's assignments and the stored opportunities."""
    known = {p.id: p for items in opps.values() for p in items}
    return PlanContext(
        now_s, horizon_end_s, {oid: known[a.opportunity_id] for oid, a in assignments.items()}
    )
