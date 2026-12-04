from __future__ import annotations

import math
from dataclasses import replace

import pytest
from hypothesis import HealthCheck, event, given, settings
from hypothesis import strategies as st

from planner import access, pipeline
from planner.explain import check_reason
from planner.lifecycle import next_status
from planner.model import (
    AccessDiagnostics,
    Fleet,
    FleetSat,
    Opportunity,
    OrderSpec,
    OrderState,
    PassRecord,
    Reason,
    Target,
)
from planner.params import (
    COLLECTION_S,
    FROZEN_WINDOW_S,
    HORIZON_H,
    LIVE_MAX_OPPORTUNITIES,
    LIVE_MAX_PAIR_CANDIDATES,
)
from planner.solve_greedy import solve_greedy
from tests.planner import preset

DAY0 = 1_796_256_000.0  # Thu 2026-12-03 00:00 UTC

FLEET = Fleet(
    sats=tuple(FleetSat(f"SAT-{k:02d}", 90000 + k, f"TEST {k}", {}) for k in range(1, 5)),
    epoch_s=DAY0,
    source="test",
)


@pytest.fixture(scope="module", autouse=True)
def one_worker():
    # Reproducible solves: one CP-SAT worker for every plan in this module.
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("SOLVER_WORKERS", "1")
        yield


def at(h: int, m: int = 0) -> float:
    return DAY0 + h * 3600.0 + m * 60.0


def opp(order_id: str, start: float, sat: str = "SAT-01", k: int = 0) -> Opportunity:
    return Opportunity(
        id=f"{order_id}-{k}",
        order_id=order_id,
        sat_id=sat,
        start_s=start,
        end_s=start + COLLECTION_S,
        off_nadir_deg=10.0,
        los=(0.0, 0.0, 1.0),
        rev=int((start - DAY0) // 5900.0),
    )


def order(oid: str, priority: int = 3) -> OrderSpec:
    return OrderSpec(oid, oid, Target(0.0, 0.0), DAY0, DAY0 + 3 * 86400.0, priority)


def lit(opps: list[Opportunity]) -> AccessDiagnostics:
    return AccessDiagnostics(
        tuple(
            PassRecord(o.sat_id, o.start_s, o.end_s, o.off_nadir_deg, (o.start_s,), (o.start_s,))
            for o in opps
        )
    )


def world(*opps_list: Opportunity):
    by: dict[str, list[Opportunity]] = {}
    for o in opps_list:
        by.setdefault(o.order_id, []).append(o)
    return by, {oid: lit(items) for oid, items in by.items()}


def submitted(*ids: str) -> dict[str, OrderState]:
    return {i: OrderState(i, "SUBMITTED", None, None) for i in ids}


def carry(decisions) -> dict[str, OrderState]:
    return {
        oid: OrderState(oid, d.status, d.opportunity_id, d.reason) for oid, d in decisions.items()
    }


def test_pipeline_greedy_never_sets_status():
    # Greedy puts H on its earliest slot and blocks L; CP-SAT moves H later and fits both.
    h0, h1 = opp("H", at(12), k=0), opp("H", at(12) + 1000.0, k=1)
    l0 = opp("L", at(12) + 5.0)
    opps, diags = world(h0, h1, l0)
    orders = [order("H", 5), order("L", 4)]
    out = pipeline.plan(orders, submitted("H", "L"), opps, diags, FLEET, at(10))

    assert set(out.greedy.assignments) == {"H"}
    assert out.greedy.assignments["H"].opportunity_id == h0.id
    assert out.cpsat.solver == "CPSAT" and out.greedy.solver == "GREEDY"
    assert set(out.cpsat.assignments) == {"H", "L"}
    for oid, d in out.decisions.items():
        assert d.status == "SCHEDULED"
        assert d.opportunity_id == out.cpsat.assignments[oid].opportunity_id
    assert out.decisions["H"].opportunity_id == h1.id
    assert out.summary.startswith("CP-SAT scheduled 2 of 2 orders")


def test_plan_runs_greedy_on_the_same_input():
    opps, diags = world(opp("A", at(12)), opp("B", at(13), sat="SAT-02"))
    orders = [order("A"), order("B")]
    out = pipeline.plan(orders, submitted("A", "B"), opps, diags, FLEET, at(10))
    inp, _d = pipeline.solve_input(orders, submitted("A", "B"), opps, diags, at(10))
    assert out.greedy.assignments == solve_greedy(inp).assignments


def test_past_collection_is_not_moved():
    # Plan at 10:00: A collects at 12:00 on SAT-01.
    a0 = opp("A", at(12))
    opps1, diags1 = world(a0)
    first = pipeline.plan([order("A")], submitted("A"), opps1, diags1, FLEET, at(10))
    assert first.decisions["A"].status == "SCHEDULED"

    # Re-plan at 15:00. B (priority 5) had a slot clashing with A at 12:00, now in the past.
    # C has a past slot at 13:00 and a future one at 16:30.
    b0 = opp("B", at(12) + 5.0)
    c0, c1 = opp("C", at(13), sat="SAT-02", k=0), opp("C", at(16, 30), sat="SAT-02", k=1)
    opps2, diags2 = world(a0, b0, c0, c1)
    states = {**carry(first.decisions), **submitted("B", "C")}
    orders = [order("A"), order("B", 5), order("C")]
    now = at(15)
    out = pipeline.plan(orders, states, opps2, diags2, FLEET, now)

    a = out.decisions["A"]
    assert a.status == "SCHEDULED" and a.opportunity_id == a0.id
    assert a.reason.code == "FROZEN" and a.reason.facts["started"] is True
    assert not a.changed
    assert out.decisions["B"].status == "REJECTED"
    assert out.decisions["B"].reason.code == "REJECTED_NO_ACCESS"
    assert out.decisions["C"].opportunity_id == c1.id
    for oid, asg in out.cpsat.assignments.items():
        if oid != "A":
            assert asg.start_s >= now
    for res in (out.cpsat, out.greedy):
        assert res.assignments["A"].opportunity_id == a0.id
    assert "0 orders moved, 0 bumped" in out.summary


def test_missing_previous_opportunity_raises():
    # Callers pass the stored, unwindowed opportunities; a placed order whose slot is missing
    # from them is an inconsistent state, not something to re-plan silently.
    states = {"A": OrderState("A", "SCHEDULED", "A-old", Reason("SCHEDULED", {}, "x"))}
    opps, diags = world(opp("A", at(16)))
    with pytest.raises(ValueError, match="A-old"):
        pipeline.solve_input([order("A")], states, opps, diags, at(15))
    with pytest.raises(ValueError, match="A-old"):
        pipeline.plan([order("A")], states, opps, diags, FLEET, at(15))


@pytest.mark.parametrize(
    ("offset_s", "a_status", "a_code", "b_status", "b_code"),
    [
        (1800.0, "SCHEDULED", "FROZEN", "REJECTED", "REJECTED_TAKEN"),
        (FROZEN_WINDOW_S, "REJECTED", "BUMPED", "SCHEDULED", "SCHEDULED"),
    ],
)
def test_future_slot_inside_frozen_window_is_kept(offset_s, a_status, a_code, b_status, b_code):
    # A was placed at now + offset; B (priority 5) arrives with one slot clashing with A's.
    # Inside the frozen window A keeps its slot; at exactly now + 1 h it is not frozen.
    now = at(10)
    a0 = opp("A", now + offset_s)
    b0 = opp("B", now + offset_s + 5.0)
    opps, diags = world(a0, b0)
    reason = Reason("SCHEDULED", {}, "Scheduled earlier.")
    states = {
        "A": OrderState("A", "SCHEDULED", a0.id, reason),
        **submitted("B"),
    }
    inp, w_diags = pipeline.solve_input([order("A"), order("B", 5)], states, opps, diags, now)
    out = pipeline.plan([order("A"), order("B", 5)], states, opps, diags, FLEET, now)
    a, b = out.decisions["A"], out.decisions["B"]
    assert (a.status, a.reason.code) == (a_status, a_code)
    assert (b.status, b.reason.code) == (b_status, b_code)
    for d in (a, b):
        assert check_reason(d, inp, out.cpsat, w_diags) == [], d


def test_rejected_orders_are_excluded_and_passed_through():
    reason = Reason("REJECTED_DARK", {"geometric_passes": 1, "daylight_passes": 0}, "dark")
    states = {
        "R": OrderState("R", "REJECTED", None, reason),
        **submitted("A"),
    }
    opps, diags = world(opp("R", at(12)), opp("A", at(13), sat="SAT-02"))
    orders = [order("R"), order("A")]
    inp, _d = pipeline.solve_input(orders, states, opps, diags, at(10))
    assert [o.id for o in inp.orders] == ["A"]
    out = pipeline.plan(orders, states, opps, diags, FLEET, at(10))
    assert "R" not in out.cpsat.assignments and "R" not in out.greedy.assignments
    r = out.decisions["R"]
    assert (r.status, r.reason, r.changed) == ("REJECTED", reason, False)
    assert out.summary.startswith("CP-SAT scheduled 1 of 1 order")


def test_horizon_defaults_to_72_hours():
    late = opp("A", at(10) + HORIZON_H * 3600.0 + 60.0)
    opps, diags = world(late)
    out = pipeline.plan([order("A")], submitted("A"), opps, diags, FLEET, at(10))
    assert out.decisions["A"].reason.code == "REJECTED_NO_ACCESS"
    longer = at(10) + HORIZON_H * 3600.0 + 3600.0
    out2 = pipeline.plan(
        [order("A")], submitted("A"), opps, diags, FLEET, at(10), horizon_end_s=longer
    )
    assert out2.decisions["A"].status == "SCHEDULED"


def test_missing_access_raises():
    with pytest.raises(ValueError, match="A"):
        pipeline.plan([order("A")], submitted("A"), {}, {}, FLEET, at(10))


# On the fixture fleet --------------------------------------------------------------------


def _access(o: OrderSpec, now: float):
    return access.order_access(
        o, preset.fleet(), preset.ephemeris(), (now, now + HORIZON_H * 3600.0)
    )


def test_rejects_unreachable_targets():
    now = preset.ANCHOR_S + 6 * 3600.0
    polar = OrderSpec("POLAR", "Polar", Target(89.5, 10.0), now, now + 48 * 3600.0, 3)
    tgt, t = preset.night_overhead(now + 2 * FROZEN_WINDOW_S)
    night = OrderSpec("NIGHT", "Night", tgt, t - 1800.0, t + 1800.0, 3)
    orders = [polar, night]
    opps, diags = {}, {}
    for o in orders:
        opps[o.id], diags[o.id] = _access(o, now)
    assert diags["NIGHT"].geometric_passes > 0

    out = pipeline.plan(orders, submitted("POLAR", "NIGHT"), opps, diags, preset.fleet(), now)
    assert out.decisions["POLAR"].status == "REJECTED"
    assert out.decisions["POLAR"].reason.code == "REJECTED_NO_ACCESS"
    assert out.decisions["NIGHT"].status == "REJECTED"
    assert out.decisions["NIGHT"].reason.code == "REJECTED_DARK"
    assert out.cpsat.assignments == {}


def _check(decisions, inp, res, diags) -> None:
    for oid, d in decisions.items():
        assert check_reason(d, inp, res, diags) == [], (oid, d)


@settings(
    deadline=None,
    max_examples=10,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.function_scoped_fixture],
)
@given(
    hour=st.integers(min_value=0, max_value=23),
    minute=st.integers(min_value=0, max_value=59),
    gap_min=st.integers(min_value=0, max_value=180),
    data=st.data(),
)
def test_every_order_has_a_true_reason_through_plan(hour, minute, gap_min, data):
    _orders, opps, diags = preset.preset()
    fleet = preset.fleet()
    now1 = preset.ANCHOR_S + hour * 3600.0 + minute * 60.0
    orders1, states1 = preset.sandbox(now1)
    first = pipeline.plan(orders1, states1, opps, diags, fleet, now1)
    inp1, diags1 = pipeline.solve_input(orders1, states1, opps, diags, now1)
    assert set(first.decisions) == set(states1)
    _check(first.decisions, inp1, first.cpsat, diags1)

    # Later, a priority-5 order arrives aimed at one of the planned collections.
    now2 = now1 + gap_min * 60.0
    later = sorted(
        (a for a in first.cpsat.assignments.values() if a.start_s > now2 + FROZEN_WINDOW_S),
        key=lambda a: a.order_id,
    )
    by_id = {o.id: o for o in orders1}
    new_orders = []
    opps2, diags2 = dict(opps), dict(diags)
    if later:
        a = data.draw(st.sampled_from(later))
        new = replace(
            by_id[a.order_id],
            id="ORD-NEW",
            name="New order",
            priority=5,
            window_start_s=a.start_s - 10.0,
            window_end_s=a.start_s + 25.0,
        )
        opps2[new.id], diags2[new.id] = _access(new, now2)
        new_orders.append(new)
    orders2 = orders1 + new_orders
    states2 = {**carry(first.decisions), **submitted(*(o.id for o in new_orders))}
    second = pipeline.plan(orders2, states2, opps2, diags2, fleet, now2)
    inp2, diags2w = pipeline.solve_input(orders2, states2, opps2, diags2, now2)
    assert set(second.decisions) == set(states2)
    by_id2 = {o.id: o for o in orders2}
    for oid, d in second.decisions.items():
        event(f"{d.reason.code} changed={d.changed}")
        prev = states2[oid]
        if prev.status != "REJECTED":
            asg = second.cpsat.assignments.get(oid)
            new_opp = asg.opportunity_id if asg is not None else None
            waits = by_id2[oid].window_end_s > inp2.horizon_end_s
            assert d.status == next_status(prev.status, prev.opportunity_id, new_opp, waits)
        carried = d.reason == first.decisions.get(oid, d).reason and oid in first.decisions
        if carried:
            assert check_reason(d, inp1, first.cpsat, diags1) == [], (oid, d)
        else:
            assert check_reason(d, inp2, second.cpsat, diags2w) == [], (oid, d)
    assert math.isfinite(second.cpsat.solve_ms)


def test_over_the_build_budget_the_plan_is_the_greedy_fallback_and_says_so():
    h0, h1 = opp("H", at(12), k=0), opp("H", at(12) + 1000.0, k=1)
    l0 = opp("L", at(12) + 5.0)
    opps, diags = world(h0, h1, l0)
    orders = [order("H", 5), order("L", 4)]
    out = pipeline.plan(orders, submitted("H", "L"), opps, diags, FLEET, at(10), build_budget_s=0.0)
    assert out.cpsat.status == "TOO_LARGE"
    inp, w_diags = pipeline.solve_input(orders, submitted("H", "L"), opps, diags, at(10))
    for d in out.decisions.values():
        assert check_reason(d, inp, out.cpsat, w_diags) == [], d
    assert out.summary.startswith(
        "Too large for a live CP-SAT solve, so the greedy fallback scheduled 1 of 2 orders"
    )


def test_live_plans_use_the_size_limits(monkeypatch):
    seen = {}
    real = pipeline.solve_cpsat

    def spy(inp, **kwargs):
        seen.update(kwargs)
        return real(inp, **kwargs)

    monkeypatch.setattr(pipeline, "solve_cpsat", spy)
    opps, diags = world(opp("A", at(12)))
    pipeline.plan([order("A")], submitted("A"), opps, diags, FLEET, at(10))
    assert seen["max_opportunities"] == LIVE_MAX_OPPORTUNITIES
    assert seen["max_pair_candidates"] == LIVE_MAX_PAIR_CANDIDATES
    assert seen["build_deadline_s"] is not None
