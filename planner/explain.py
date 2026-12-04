"""Decisions and reasons: after a CP-SAT run every order gets a status and a reason.

A reason is a code, plain JSON facts and a sentence. Every code has a condition (spec 7.8) and
check_reason tests it from the solve inputs alone, so a reason that is not literally true is
caught. Times always read "Fri 14:02 UTC": the sentence is stored and read later.

Planned interval: a plan covers [now, horizon end], so an order is planned over
[max(window start, now), min(window end, horizon end)]. Rejection sentences claim only that
interval: when the window starts before now the facts carry from_s (the plan's now) and the
sentence says "from <time>"; when it ends after the horizon the facts carry to_s and the
sentence names the end of the plan horizon. An unassigned SUBMITTED order whose window runs past
the horizon stays SUBMITTED with PAST_HORIZON when defer is on (DEFER_ORDERS_PAST_HORIZON).

Blockers: for an opportunity P of order O, the orders in the plan that stand in P's way, with O
itself left out (an order never blocks its own old slot). A blocker is of kind "conflict" when
its collection clashes with P on the same satellite, else "rev_full" when it is one of the
MAX_PER_REV collections already on P's revolution. The named blocker is the highest-value one,
ties to the lowest order id.

REJECTED_TAKEN counts opportunities ("slots"), not passes: a pass offers several slots.
FROZEN has a second sentence for a collection that already started, since "starts within the
hour" would not be true for it.
"""

from __future__ import annotations

from datetime import UTC, datetime

from planner import params
from planner.conflicts import Placement, in_conflict
from planner.lifecycle import next_status
from planner.model import (
    AccessDiagnostics,
    Decision,
    Fleet,
    Opportunity,
    OrderSpec,
    OrderState,
    Reason,
    SolveInput,
    SolveResult,
    Status,
)
from planner.params import FROZEN_WINDOW_S, MAX_PER_REV

CODES: dict[str, frozenset[str]] = {
    "SCHEDULED": frozenset({"SCHEDULED"}),
    "FROZEN": frozenset({"SCHEDULED", "MOVED"}),
    "MOVED_BY_ORDER": frozenset({"MOVED"}),
    "MOVED_PLAN": frozenset({"MOVED"}),
    "REJECTED_NO_ACCESS": frozenset({"REJECTED"}),
    "REJECTED_DARK": frozenset({"REJECTED"}),
    "REJECTED_TAKEN": frozenset({"REJECTED"}),
    "BUMPED": frozenset({"REJECTED"}),
    "PAST_HORIZON": frozenset({"SUBMITTED"}),
}
_ASSIGNED = frozenset({"SCHEDULED", "FROZEN", "MOVED_BY_ORDER", "MOVED_PLAN"})
_DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


# Rendering ---------------------------------------------------------------------------------


def _clock(t: float) -> str:
    """Weekday and HH:MM (UTC), for example "Fri 14:02"."""
    dt = datetime.fromtimestamp(t, UTC)
    return f"{_DAYS[dt.weekday()]} {dt.hour:02d}:{dt.minute:02d}"


def _interval(f: dict, whole: str) -> str:
    """The planned part of the window as a phrase; whole when the plan covered all of it."""
    a, b = f.get("from_s"), f.get("to_s")
    if a is None and b is None:
        return whole
    if a is None:
        return f"in the window up to the end of the plan horizon, {_clock(b)} UTC"
    if b is None:
        return f"from {_clock(a)} UTC to the end of the window"
    return f"from {_clock(a)} UTC to the end of the plan horizon, {_clock(b)} UTC"


def _clipped(f: dict) -> str:
    """ " <interval>" when the plan covered only part of the window, else nothing."""
    return f" {_interval(f, '')}" if "from_s" in f or "to_s" in f else ""


def _deg(x: float) -> str:
    """Off-nadir angle in whole degrees (rounded)."""
    return f"{x:.0f}"


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def render(code: str, facts: dict) -> str:
    """The sentence for a reason code and its facts."""
    f = facts
    if code == "SCHEDULED":
        when = _clock(f["start_s"])
        return f"Scheduled on {f['sat_id']} at {when} UTC, {_deg(f['off_nadir_deg'])}° off-nadir."
    if code == "FROZEN":
        when = _clock(f["start_s"])
        if f["started"]:
            return f"Locked: collection started on {f['sat_id']} at {when} UTC."
        return f"Locked: collection starts within the hour on {f['sat_id']} at {when} UTC."
    if code == "MOVED_BY_ORDER":
        head = f"Moved to {f['sat_id']} at {_clock(f['start_s'])} UTC: "
        slot = _clock(f["previous_start_s"])
        blk, prio = f["blocker_order_id"], f["blocker_priority"]
        if f["blocker_kind"] == "conflict":
            return (
                f"{head}{blk} (priority {prio}) now collects on {f['previous_sat_id']} at "
                f"{_clock(f['blocker_start_s'])} UTC, too close to the {slot} slot."
            )
        return (
            f"{head}the {f['previous_sat_id']} orbit holding the {slot} slot is full "
            f"({blk}, priority {prio})."
        )
    if code == "MOVED_PLAN":
        when = _clock(f["start_s"])
        return f"Moved to {f['sat_id']} at {when} UTC to fit more orders overall."
    if code == "REJECTED_NO_ACCESS":
        limit = f"{f['max_off_nadir_deg']:g}"
        where = _interval(f, "during the window")
        return f"Rejected: no satellite passes within {limit}° off-nadir {where}."
    if code == "REJECTED_DARK":
        where = _interval(f, "in the window")
        return f"Rejected: the target is in darkness at every collection slot {where}."
    if code == "REJECTED_TAKEN":
        where = f"{f['best_sat_id']} at {_clock(f['best_start_s'])} UTC"
        blk, prio = f["best_blocker_order_id"], f["best_blocker_priority"]
        if f["best_blocker_kind"] == "conflict":
            when = _clock(f["best_blocker_start_s"])
            tail = f"is too close to {blk} (priority {prio}) at {when} UTC"
        else:
            tail = f"is on a full orbit ({blk}, priority {prio})"
        if f["slots"] == 1:
            return f"Rejected: the only slot{_clipped(f)}, {where}, {tail}."
        return (
            f"Rejected: all {f['slots']} slots{_clipped(f)} are taken. "
            f"The best one, {where}, {tail}."
        )
    if code == "BUMPED":
        sat, slot = f["previous_sat_id"], _clock(f["previous_start_s"])
        blk, prio = f["blocker_order_id"], f["blocker_priority"]
        if f["blocker_kind"] == "conflict":
            when = _clock(f["blocker_start_s"])
            return (
                f"Bumped: {blk} (priority {prio}) now collects on {sat} at {when} UTC, "
                f"too close to the {slot} slot, and no other pass fits{_clipped(f)}."
            )
        return (
            f"Bumped: the {sat} orbit holding the {slot} slot is full ({blk}, priority {prio}) "
            f"and no other pass fits{_clipped(f)}."
        )
    if code == "PAST_HORIZON":
        return (
            "Not decided yet: the window runs past the plan horizon, which ends "
            f"{_clock(f['horizon_end_s'])} UTC."
        )
    raise ValueError(f"unknown reason code {code}")


# Shared fact builders ----------------------------------------------------------------------


def _slot_facts(p: Opportunity, sat_id: str) -> dict:
    return {"opportunity_id": p.id, "sat_id": sat_id, "start_s": p.start_s}


def _prev_facts(p: Opportunity, sat_id: str) -> dict:
    return {
        "previous_opportunity_id": p.id,
        "previous_sat_id": sat_id,
        "previous_start_s": p.start_s,
    }


def _blocker_facts(blk: str, kind: str, start_s: float, orders: dict[str, OrderSpec]) -> dict:
    """The named blocker; start_s is the start of the blocker's own collection."""
    return {
        "blocker_order_id": blk,
        "blocker_priority": orders[blk].priority,
        "blocker_kind": kind,
        "blocker_start_s": start_s,
    }


def _interval_facts(order: OrderSpec, inp: SolveInput) -> dict:
    """from_s when the window starts before the plan's now, to_s when it ends after the
    horizon: the edges of the planned interval that differ from the window's own."""
    out: dict = {}
    if order.window_start_s < inp.now_s:
        out["from_s"] = inp.now_s
    if order.window_end_s > inp.horizon_end_s:
        out["to_s"] = inp.horizon_end_s
    return out


def _rank(orders: dict[str, OrderSpec]):
    return lambda oid: (-orders[oid].value, oid)


def _by_time(opps: list[Opportunity]) -> list[Opportunity]:
    return sorted(opps, key=lambda p: (p.start_s, p.id))


def _best(opps: list[Opportunity]) -> Opportunity:
    """Lowest off-nadir, ties to the earliest start, then id."""
    return min(opps, key=lambda p: (p.off_nadir_deg, p.start_s, p.id))


def _taken_facts(
    opps: list[Opportunity],
    blocker_of: dict[str, tuple[str, str, float]],
    orders: dict[str, OrderSpec],
    sat_id: str,
) -> dict:
    best = _best(opps)
    b_id, b_kind, b_start = blocker_of[best.id]
    return {
        "slots": len(opps),
        "blockers": [
            {
                "opportunity_id": p.id,
                "order_id": blocker_of[p.id][0],
                "priority": orders[blocker_of[p.id][0]].priority,
                "kind": blocker_of[p.id][1],
                "start_s": blocker_of[p.id][2],
            }
            for p in _by_time(opps)
        ],
        "best_opportunity_id": best.id,
        "best_sat_id": sat_id,
        "best_start_s": best.start_s,
        "best_blocker_order_id": b_id,
        "best_blocker_priority": orders[b_id].priority,
        "best_blocker_kind": b_kind,
        "best_blocker_start_s": b_start,
    }


def _own(known: dict[str, Opportunity], opp_id: str | None, order_id: str) -> Opportunity | None:
    """The opportunity with this id if it still exists and belongs to the order."""
    p = known.get(opp_id) if opp_id is not None else None
    return p if p is not None and p.order_id == order_id else None


# decide ------------------------------------------------------------------------------------


class _Plan:
    """The new plan's placements, for finding who blocks a given opportunity."""

    def __init__(self, inp: SolveInput, result: SolveResult, fleet: Fleet) -> None:
        self.inp = inp
        self.fleet = fleet
        self.orders = {o.id: o for o in inp.orders}
        self.known = {o.id: o for opps in inp.opportunities.values() for o in opps}
        self.assigned = {oid: self.known[a.opportunity_id] for oid, a in result.assignments.items()}
        self.full = self._placement(None)

    def _placement(self, without: str | None) -> Placement:
        placement = Placement()
        for oid, p in self.assigned.items():
            if oid != without:
                placement.place(p)
        return placement

    def sat(self, sat_id: str) -> str:
        return self.fleet.by_id(sat_id).sat_id

    def blocker(self, p: Opportunity, order_id: str) -> tuple[str, str, float] | None:
        """(order id, kind, its collection start) of the highest-value blocker of p, or None
        when p is free."""
        placement = self._placement(order_id) if order_id in self.assigned else self.full
        ids = [b for b in placement.blockers(p) if b != order_id]
        if not ids:
            return None
        blk = min(ids, key=_rank(self.orders))
        q = self.assigned[blk]
        return blk, "conflict" if in_conflict(p, q) else "rev_full", q.start_s

    def all_blocked(self, order_id: str) -> dict[str, tuple[str, str, float]]:
        """Blocker per opportunity of the order; raises if one is free (result not maximal)."""
        out = {}
        for p in self.inp.opportunities.get(order_id, []):
            blk = self.blocker(p, order_id)
            if blk is None:
                raise ValueError(
                    f"{order_id} is unassigned but {p.id} is free: the result is not maximal"
                )
            out[p.id] = blk
        return out


def _rejection(plan: _Plan, order_id: str, diag: AccessDiagnostics, prev_id: str | None) -> Reason:
    extra = {
        **_interval_facts(plan.orders[order_id], plan.inp),
        **({"previous_opportunity_id": prev_id} if prev_id is not None else {}),
    }
    opps = plan.inp.opportunities.get(order_id, [])
    if bool(opps) != (diag.daylight_passes > 0):
        raise ValueError(
            f"{order_id}: {len(opps)} opportunities but {diag.daylight_passes} sunlit passes; "
            "opportunities and diagnostics must come from the same as_of window"
        )
    if diag.geometric_passes == 0:
        limit = plan.orders[order_id].max_off_nadir_deg
        facts = {"max_off_nadir_deg": limit, "geometric_passes": 0, **extra}
        return Reason("REJECTED_NO_ACCESS", facts, render("REJECTED_NO_ACCESS", facts))
    if diag.daylight_passes == 0:
        facts = {"geometric_passes": diag.geometric_passes, "daylight_passes": 0, **extra}
        return Reason("REJECTED_DARK", facts, render("REJECTED_DARK", facts))
    blocked = plan.all_blocked(order_id)
    facts = {**_taken_facts(opps, blocked, plan.orders, plan.sat(_best(opps).sat_id)), **extra}
    return Reason("REJECTED_TAKEN", facts, render("REJECTED_TAKEN", facts))


def _decide_one(
    plan: _Plan,
    state: OrderState,
    result: SolveResult,
    diags: dict[str, AccessDiagnostics],
    defer: bool,
) -> Decision:
    oid = state.order_id
    if state.status == "REJECTED":
        if state.reason is None:
            raise ValueError(f"{oid}: rejected without a reason")
        return Decision(oid, "REJECTED", state.opportunity_id, state.reason, False)

    a = result.assignments.get(oid)
    new_id = a.opportunity_id if a is not None else None
    order = plan.orders[oid]
    waits = defer and order.window_end_s > plan.inp.horizon_end_s
    status: Status = next_status(state.status, state.opportunity_id, new_id, defer=waits)
    changed = status != state.status or new_id != state.opportunity_id
    now = plan.inp.now_s

    if status == "SUBMITTED":
        # Still waiting: the reason names this plan's horizon end, so it is set on every run.
        facts = {"horizon_end_s": plan.inp.horizon_end_s}
        reason = Reason("PAST_HORIZON", facts, render("PAST_HORIZON", facts))
        return Decision(oid, status, None, reason, False)

    if not changed:
        if oid in plan.inp.frozen:
            p = plan.assigned[oid]
            facts = {**_slot_facts(p, plan.sat(p.sat_id)), "started": p.start_s < now}
            return Decision(
                oid, status, new_id, Reason("FROZEN", facts, render("FROZEN", facts)), False
            )
        if state.reason is None:
            raise ValueError(f"{oid}: stays put but has no reason to keep")
        return Decision(oid, status, new_id, state.reason, False)

    if status == "SCHEDULED":
        p = plan.assigned[oid]
        facts = {**_slot_facts(p, plan.sat(p.sat_id)), "off_nadir_deg": p.off_nadir_deg}
        return Decision(
            oid, status, new_id, Reason("SCHEDULED", facts, render("SCHEDULED", facts)), True
        )

    prev = _own(plan.known, state.opportunity_id, oid)
    if status == "MOVED":
        p = plan.assigned[oid]
        blk = plan.blocker(prev, oid) if prev is not None else None
        if blk is None:
            facts = {
                **_slot_facts(p, plan.sat(p.sat_id)),
                "previous_opportunity_id": state.opportunity_id,
            }
            code = "MOVED_PLAN"
        else:
            facts = {
                **_slot_facts(p, plan.sat(p.sat_id)),
                **_prev_facts(prev, plan.sat(prev.sat_id)),
                **_blocker_facts(*blk, plan.orders),
            }
            code = "MOVED_BY_ORDER"
        return Decision(oid, status, new_id, Reason(code, facts, render(code, facts)), True)

    # REJECTED. A previously placed order whose old slot is held is BUMPED; otherwise the reason
    # comes from what is true now (no access, dark, or every slot taken).
    if state.status in ("SCHEDULED", "MOVED") and prev is not None:
        blk = plan.blocker(prev, oid)
        if blk is not None:
            plan.all_blocked(oid)  # "no other pass fits" must hold
            facts = {
                **_prev_facts(prev, plan.sat(prev.sat_id)),
                **_blocker_facts(*blk, plan.orders),
                **_interval_facts(order, plan.inp),
            }
            return Decision(
                oid, status, None, Reason("BUMPED", facts, render("BUMPED", facts)), True
            )
    prev_id = state.opportunity_id if state.status in ("SCHEDULED", "MOVED") else None
    return Decision(oid, status, None, _rejection(plan, oid, diags[oid], prev_id), True)


def decide(
    inp: SolveInput,
    states: dict[str, OrderState],
    result: SolveResult,
    diags: dict[str, AccessDiagnostics],
    fleet: Fleet,
    defer_past_horizon: bool | None = None,
) -> dict[str, Decision]:
    """Status and reason for every order in states (and any order of inp not in states, which
    counts as SUBMITTED). REJECTED orders pass through unchanged. Only CP-SAT runs set
    statuses (spec 7.7), so a greedy result is refused.

    defer_past_horizon (default params.DEFER_ORDERS_PAST_HORIZON, read at call time) keeps an
    unassigned SUBMITTED order whose window runs past inp.horizon_end_s SUBMITTED with
    PAST_HORIZON; off, it is rejected with a reason scoped to the planned interval."""
    defer = params.DEFER_ORDERS_PAST_HORIZON if defer_past_horizon is None else defer_past_horizon
    if result.solver != "CPSAT":
        raise ValueError(f"only CP-SAT results set statuses, got {result.solver}")
    plan = _Plan(inp, result, fleet)
    ids = list(states) + [o.id for o in inp.orders if o.id not in states]
    out: dict[str, Decision] = {}
    for oid in ids:
        state = states.get(oid) or OrderState(oid, "SUBMITTED", None, None)
        out[oid] = _decide_one(plan, state, result, diags, defer)
    return out


# check_reason ------------------------------------------------------------------------------


def _oracle(p: Opportunity, order_id: str, others: list[Opportunity]) -> dict[str, str]:
    """Blocker order id -> kind for p, recomputed with plain loops (independent of Placement).

    Independent of decide for the blocker and condition logic only: rendering, fact builders,
    _rank and in_conflict itself are shared with decide.
    """
    same_rev = {q.order_id for q in others if (q.sat_id, q.rev) == (p.sat_id, p.rev)}
    full = len(same_rev) >= MAX_PER_REV
    out: dict[str, str] = {}
    for q in others:
        if q.order_id == order_id:
            continue
        if in_conflict(p, q):
            out[q.order_id] = "conflict"
        elif full and q.order_id in same_rev:
            out[q.order_id] = "rev_full"
    return out


def check_reason(
    decision: Decision,
    inp: SolveInput,
    result: SolveResult,
    diags: dict[str, AccessDiagnostics],
) -> list[str]:
    """Problems with a decision's reason; empty when its condition (spec 7.8) holds.

    Recomputes everything from the inputs and the result, then checks the facts and the
    sentence match. Check a carried-over reason against the plan that issued it.
    """
    oid = decision.order_id
    r = decision.reason
    if r is None:
        return [f"{oid}: no reason"]
    if r.code not in CODES:
        return [f"{oid}: unknown reason code {r.code}"]
    errs: list[str] = []
    if decision.status not in CODES[r.code]:
        errs.append(f"{oid}: status {decision.status} does not fit reason {r.code}")

    orders = {o.id: o for o in inp.orders}
    known = {o.id: o for opps in inp.opportunities.values() for o in opps}
    others: list[Opportunity] = []
    for k, a in result.assignments.items():
        if k == oid:
            continue
        q = known.get(a.opportunity_id)
        if q is None:
            return [*errs, f"{oid}: result names unknown opportunity {a.opportunity_id}"]
        others.append(q)
    a = result.assignments.get(oid)
    prev_id = inp.previous.get(oid)
    now = inp.now_s

    def blockers(p: Opportunity) -> dict[str, str]:
        return _oracle(p, oid, others)

    start_of = {q.order_id: q.start_s for q in others}

    def named(blk: dict[str, str]) -> tuple[str, str, float]:
        b = min(blk, key=_rank(orders))
        return b, blk[b], start_of[b]

    if r.code in _ASSIGNED:
        if a is None:
            return [*errs, f"{oid}: reason {r.code} but the order is not assigned"]
        if a.opportunity_id != decision.opportunity_id:
            errs.append(
                f"{oid}: decision slot {decision.opportunity_id} but plan has {a.opportunity_id}"
            )
        p = known.get(a.opportunity_id)
        if p is None:
            return [*errs, f"{oid}: assigned to unknown opportunity {a.opportunity_id}"]
    else:
        if a is not None:
            return [*errs, f"{oid}: reason {r.code} but the order is assigned"]
        if decision.opportunity_id is not None:
            errs.append(f"{oid}: rejected but names slot {decision.opportunity_id}")
        p = None

    expected: dict | None = None
    code = r.code
    if code == "SCHEDULED":
        if prev_id is not None:
            errs.append(f"{oid}: SCHEDULED but it already had slot {prev_id}")
        expected = {**_slot_facts(p, p.sat_id), "off_nadir_deg": p.off_nadir_deg}
    elif code == "FROZEN":
        if oid not in inp.frozen:
            errs.append(f"{oid}: FROZEN but not in the frozen set")
        if prev_id != p.id:
            errs.append(f"{oid}: FROZEN but the slot changed from {prev_id} to {p.id}")
        if not p.start_s < now + FROZEN_WINDOW_S:
            errs.append(f"{oid}: FROZEN but the collection starts after the frozen window")
        expected = {**_slot_facts(p, p.sat_id), "started": p.start_s < now}
    elif code in ("MOVED_BY_ORDER", "MOVED_PLAN"):
        if prev_id is None or prev_id == p.id:
            errs.append(f"{oid}: {code} but the slot did not change (previous {prev_id})")
            return errs
        prev = _own(known, prev_id, oid)
        blk = blockers(prev) if prev is not None else {}
        if code == "MOVED_PLAN":
            if blk:
                errs.append(f"{oid}: MOVED_PLAN but {sorted(blk)} hold the old slot")
            expected = {**_slot_facts(p, p.sat_id), "previous_opportunity_id": prev_id}
        elif not blk:
            errs.append(f"{oid}: MOVED_BY_ORDER but no order holds the old slot")
        else:
            named_blk = named(blk)
            expected = {
                **_slot_facts(p, p.sat_id),
                **_prev_facts(prev, prev.sat_id),
                **_blocker_facts(*named_blk, orders),
            }
    elif code == "PAST_HORIZON":
        if prev_id is not None:
            errs.append(f"{oid}: PAST_HORIZON but it held slot {prev_id}")
        if oid not in orders:
            return [*errs, f"{oid}: PAST_HORIZON without the order"]
        if not orders[oid].window_end_s > inp.horizon_end_s:
            errs.append(f"{oid}: PAST_HORIZON but the window ends inside the horizon")
        expected = {"horizon_end_s": inp.horizon_end_s}
    else:
        span = _interval_facts(orders[oid], inp) if oid in orders else {}
        extra = {**span, **({"previous_opportunity_id": prev_id} if prev_id is not None else {})}
        own = inp.opportunities.get(oid, [])
        diag = diags.get(oid)
        if code == "BUMPED":
            prev = _own(known, prev_id, oid)
            if prev is None:
                return [*errs, f"{oid}: BUMPED but its previous slot {prev_id} is not available"]
            blk = blockers(prev)
            if not blk:
                return [*errs, f"{oid}: BUMPED but no order holds the old slot"]
            free = [q.id for q in own if not blockers(q)]
            if free:
                errs.append(f"{oid}: BUMPED says no other pass fits but {free} are free")
            named_blk = named(blk)
            expected = {
                **_prev_facts(prev, prev.sat_id),
                **_blocker_facts(*named_blk, orders),
                **span,
            }
        elif diag is None or oid not in orders:
            return [*errs, f"{oid}: {code} without the order or its diagnostics"]
        elif code == "REJECTED_NO_ACCESS":
            if diag.geometric_passes != 0 or own:
                errs.append(f"{oid}: NO_ACCESS but it has {diag.geometric_passes} passes")
            expected = {
                "max_off_nadir_deg": orders[oid].max_off_nadir_deg,
                "geometric_passes": 0,
                **extra,
            }
        elif code == "REJECTED_DARK":
            if diag.geometric_passes == 0 or diag.daylight_passes != 0 or own:
                errs.append(
                    f"{oid}: DARK but {diag.geometric_passes} passes, "
                    f"{diag.daylight_passes} sunlit, {len(own)} slots"
                )
            expected = {
                "geometric_passes": diag.geometric_passes,
                "daylight_passes": diag.daylight_passes,
                **extra,
            }
        else:  # REJECTED_TAKEN
            if not own:
                return [*errs, f"{oid}: TAKEN but the order has no slot"]
            per = {q.id: blockers(q) for q in own}
            free = [q for q, blk in per.items() if not blk]
            if free:
                return [*errs, f"{oid}: TAKEN but {free} are free"]
            blocker_of = {q: named(blk) for q, blk in per.items()}
            facts = _taken_facts(own, blocker_of, orders, _best(own).sat_id)
            expected = {**facts, **extra}

    if expected is not None:
        if r.facts != expected:
            errs.append(f"{oid}: facts {r.facts} do not match {expected}")
        elif r.text != render(code, expected):
            errs.append(f"{oid}: text {r.text!r} does not match {render(code, expected)!r}")
    return errs


# summary -----------------------------------------------------------------------------------


def summary(result: SolveResult, decisions: dict[str, Decision], total_orders: int) -> str:
    """One line for the plan. Counts only decisions this plan changed. "Bumped" counts orders
    that were placed before and are rejected now, whatever the rejection reason."""
    moved = sum(1 for d in decisions.values() if d.changed and d.status == "MOVED")
    bumped = sum(
        1
        for d in decisions.values()
        if d.changed and d.status == "REJECTED" and "previous_opportunity_id" in d.reason.facts
    )
    counts = (
        f"scheduled {len(result.assignments)} of {_plural(total_orders, 'order')}, "
        f"{_plural(result.value, 'value point')}, {_plural(moved, 'order')} moved, {bumped} bumped"
    )
    seconds = f"{result.solve_ms / 1000.0:.1f} s"
    if result.status == "TOO_LARGE":
        return f"Too large for a live CP-SAT solve, so the greedy fallback {counts}, in {seconds}."
    solver = {"CPSAT": "CP-SAT", "GREEDY": "Greedy"}[result.solver]
    return f"{solver} {counts}, solved in {seconds} ({result.status.lower()})."


__all__ = ["CODES", "check_reason", "decide", "render", "summary"]
