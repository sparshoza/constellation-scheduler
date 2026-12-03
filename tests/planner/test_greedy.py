from __future__ import annotations

import math

import pytest
from hypothesis import HealthCheck, given, settings

from planner.conflicts import Placement, conflict_pairs, in_conflict, validate
from planner.model import Assignment, Opportunity, OrderSpec, SolveInput, SolveResult, Target
from planner.params import COLLECTION_S, MAX_PER_REV, MOVE_PENALTY, VALUE_SCALE
from planner.solve_greedy import solve_greedy
from tests.planner.strategies import BASE_S, near_boundary_opportunities, solve_inputs

T0 = BASE_S


def _los(deg: float) -> tuple[float, float, float]:
    r = math.radians(deg)
    return (math.sin(r), 0.0, math.cos(r))


def opp(order_id, start, sat="SAT-01", deg=0.0, rev=0, k=0) -> Opportunity:
    return Opportunity(
        id=f"{order_id}-{k}",
        order_id=order_id,
        sat_id=sat,
        start_s=T0 + start,
        end_s=T0 + start + COLLECTION_S,
        off_nadir_deg=0.0,
        los=_los(deg),
        rev=rev,
    )


def order(oid, priority=3) -> OrderSpec:
    return OrderSpec(oid, oid, Target(0.0, 0.0), T0, T0 + 86400, priority)


def inp(orders, opps, previous=None, frozen=None) -> SolveInput:
    by_order: dict[str, list[Opportunity]] = {o.id: [] for o in orders}
    for o in opps:
        by_order[o.order_id].append(o)
    return SolveInput(orders, by_order, previous or {}, frozen or set(), T0)


def test_conflict_gap_rule():
    # gap needed: 10 s settle + 15 deg / 1.5 deg/s = 20 s after the 15 s collection ends: 35 s
    a, b = opp("A", 0.0, deg=0.0), opp("B", 20.0, deg=15.0)
    assert in_conflict(a, b) and in_conflict(b, a)
    c = opp("C", 40.0, deg=15.0)
    assert not in_conflict(a, c) and not in_conflict(c, a)
    assert not in_conflict(a, opp("D", 20.0, sat="SAT-02", deg=15.0))


def test_conflict_cutoff_boundary_pair():
    # Antipodal lines of sight need the widest gap: 10 + 180/1.5 = 130 s after a 15 s collection.
    a = opp("A", 0.0, deg=0.0)
    near = opp("B", 144.0, deg=180.0)
    far = opp("C", 145.0, deg=180.0)
    assert conflict_pairs([a, near]) == [(0, 1)]
    assert conflict_pairs([near, a]) == [(0, 1)]
    assert conflict_pairs([a, far]) == []
    p = Placement()
    p.place(a)
    assert not p.can_place(near)
    assert p.can_place(far)


def test_rev_cap():
    orders = [order(f"O{i}") for i in range(7)]
    opps = [opp(f"O{i}", i * 300.0) for i in range(7)]
    res = solve_greedy(inp(orders, opps))
    assert len(res.assignments) == MAX_PER_REV
    assert validate(res, inp(orders, opps)) == []


def test_greedy_prefers_value():
    orders = [order("LOW", 1), order("HIGH", 5)]
    opps = [opp("LOW", 0.0), opp("HIGH", 5.0)]
    res = solve_greedy(inp(orders, opps))
    assert set(res.assignments) == {"HIGH"}
    assert res.value == 10 and res.objective == VALUE_SCALE * 10
    assert res.solver == "GREEDY" and res.status == "FEASIBLE" and res.best_bound is None


def test_greedy_keeps_frozen():
    # LOW is frozen and conflicts with HIGH's only opportunity: LOW stays, HIGH is rejected.
    orders = [order("LOW", 1), order("HIGH", 5)]
    opps = [opp("LOW", 0.0), opp("HIGH", 5.0)]
    i = inp(orders, opps, previous={"LOW": "LOW-0"}, frozen={"LOW"})
    res = solve_greedy(i)
    assert set(res.assignments) == {"LOW"}
    assert validate(res, i) == []


def test_frozen_missing_opportunity_raises():
    orders = [order("A")]
    i = inp(orders, [opp("A", 0.0)], previous={"A": "gone"}, frozen={"A"})
    with pytest.raises(ValueError, match="missing from its opportunity list"):
        solve_greedy(i)


def test_objective_counts_moves():
    orders = [order("A", 1), order("B", 5)]
    opps = [opp("A", 0.0), opp("B", 5.0)]
    # A was scheduled, not frozen; B takes its slot, so A is unassigned: one move.
    res = solve_greedy(inp(orders, opps, previous={"A": "A-0"}))
    assert res.objective == VALUE_SCALE * 10 - MOVE_PENALTY


def test_blockers_dedup_and_rev_full():
    p = Placement()
    for i in range(MAX_PER_REV):
        p.place(opp(f"O{i}", i * 300.0))
    probe = opp("X", 2 * 300.0 + 1.0)
    assert p.rev_full("SAT-01", 0) and not p.can_place(probe)
    assert p.blockers(probe) == ["O2", "O0", "O1", "O3", "O4", "O5"]
    assert p.blockers(opp("Y", 100.0, sat="SAT-02")) == []


def test_validate_flags_problems():
    orders = [order("A"), order("B")]
    opps = [opp("A", 0.0), opp("B", 5.0)]
    i = inp(orders, opps)
    good = solve_greedy(inp(orders, [opps[0]]))
    bad = good.__class__(
        "GREEDY",
        "FEASIBLE",
        {**good.assignments, "B": solve_greedy(inp([orders[1]], [opps[1]])).assignments["B"]},
        good.value + 4,
        None,
        None,
        0.0,
    )
    assert any("conflict" in p for p in validate(bad, i))


@settings(
    max_examples=200,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.large_base_example],
)
@given(near_boundary_opportunities())
def test_conflict_pairs_equals_brute_force(opps):
    brute = {
        (i, j)
        for i in range(len(opps))
        for j in range(i + 1, len(opps))
        if in_conflict(opps[i], opps[j])
    }
    pairs = conflict_pairs(opps)
    assert set(pairs) == brute
    assert len(pairs) == len(brute)


@settings(
    max_examples=200,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.large_base_example],
)
@given(solve_inputs())
def test_greedy_always_valid(i):
    res = solve_greedy(i)
    assert validate(res, i) == []


@settings(
    max_examples=200,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.large_base_example],
)
@given(solve_inputs())
def test_greedy_is_maximal(i):
    res = solve_greedy(i)
    by_id = {o.id: o for v in i.opportunities.values() for o in v}
    placement = Placement()
    for a in res.assignments.values():
        placement.place(by_id[a.opportunity_id])
    for o in i.orders:
        if o.id not in res.assignments:
            assert not any(placement.can_place(p) for p in i.opportunities[o.id])


def _result(i, assigned: dict[str, str], value=None):
    by_id = {o.id: o for v in i.opportunities.values() for o in v}
    orders = {o.id: o for o in i.orders}
    asg = {}
    for oid, opp_id in assigned.items():
        p = by_id[opp_id]
        asg[oid] = Assignment(oid, p.id, p.sat_id, p.start_s, p.end_s, p.off_nadir_deg)
    total = sum(orders[oid].value for oid in assigned) if value is None else value
    return SolveResult("GREEDY", "FEASIBLE", asg, total, None, None, 0.0)


def test_validate_rev_cap():
    orders = [order(f"O{i}") for i in range(7)]
    opps = [opp(f"O{i}", i * 300.0) for i in range(7)]
    i = inp(orders, opps)
    res = _result(i, {f"O{k}": f"O{k}-0" for k in range(7)})
    assert any("cap" in p for p in validate(res, i))


def test_validate_frozen_not_kept():
    orders = [order("A")]
    opps = [opp("A", 0.0, k=0), opp("A", 500.0, k=1)]
    i = inp(orders, opps, previous={"A": "A-0"}, frozen={"A"})
    assert any("frozen" in p for p in validate(_result(i, {"A": "A-1"}), i))
    assert any("frozen" in p for p in validate(_result(i, {}), i))


def test_validate_foreign_opportunity():
    orders = [order("A"), order("B")]
    i = inp(orders, [opp("A", 0.0), opp("B", 500.0)])
    res = _result(i, {"A": "B-0"})
    assert any("belongs to order B" in p for p in validate(res, i))


def test_validate_value_mismatch():
    orders = [order("A", 5)]
    i = inp(orders, [opp("A", 0.0)])
    assert any("value" in p for p in validate(_result(i, {"A": "A-0"}, value=1), i))
