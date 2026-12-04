from __future__ import annotations

import math
import random
from unittest import mock

import pytest
from hypothesis import HealthCheck, given, settings
from ortools.sat.python import cp_model

from planner.conflicts import Placement, validate
from planner.model import Assignment, Opportunity, OrderSpec, SolveInput, SolveResult, Target
from planner.params import COLLECTION_S, MOVE_PENALTY, VALUE_SCALE
from planner.solve_cpsat import resolve_workers, solve_cpsat
from planner.solve_greedy import solve_greedy
from tests.planner.strategies import BASE_S, solve_inputs

T0 = BASE_S

HYPOTHESIS = settings(
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.large_base_example],
)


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


def solver_finds_nothing():
    """Make CP-SAT report UNKNOWN, as it does when the time limit ends before any solution."""
    return mock.patch.object(cp_model.CpSolver, "Solve", lambda self, *a, **k: cp_model.UNKNOWN)


def assert_bound_matches_if_optimal(res):
    if res.status == "OPTIMAL":
        assert res.best_bound == pytest.approx(res.objective)


@settings(HYPOTHESIS, max_examples=100)
@given(solve_inputs())
def test_beats_or_matches_greedy(i):
    greedy = solve_greedy(i)
    res = solve_cpsat(i, time_limit_s=5.0, workers=1)
    assert validate(greedy, i) == []
    assert validate(res, i) == []
    assert res.value >= greedy.value
    assert res.solver == "CPSAT" and res.status in ("OPTIMAL", "FEASIBLE")
    assert_bound_matches_if_optimal(res)


def test_optimal_on_known_instance():
    # One satellite, same line of sight everywhere, so the gap after a collection is 10 s settle.
    # A (priority 4, value 7) at t=20 overlaps B (priority 3, value 4) at t=0 (20 < 15 + 10) and
    # C (priority 3, value 4) at t=40 (40 < 35 + 10). B and C do not conflict (40 >= 15 + 10).
    # Greedy takes the highest value first: A alone, value 7. The optimum is B + C, value 8.
    orders = [order("A", 4), order("B", 3), order("C", 3)]
    opps = [opp("A", 20.0), opp("B", 0.0), opp("C", 40.0)]
    i = inp(orders, opps)
    assert solve_greedy(i).value == 7
    res = solve_cpsat(i, workers=1)
    assert res.value == 8 and res.status == "OPTIMAL"
    assert set(res.assignments) == {"B", "C"}
    assert res.objective == VALUE_SCALE * 8
    assert res.best_bound == pytest.approx(VALUE_SCALE * 8)
    assert validate(res, i) == []


@settings(HYPOTHESIS, max_examples=40)
@given(solve_inputs(with_previous=False))
def test_no_move_without_gain(i):
    first = solve_cpsat(i, workers=1)
    assert first.status == "OPTIMAL"
    previous = {oid: a.opportunity_id for oid, a in first.assignments.items()}
    again = SolveInput(i.orders, i.opportunities, previous, set(), i.now_s)
    second = solve_cpsat(again, workers=1)
    assert second.status == "OPTIMAL"
    assert second.assignments == first.assignments
    assert second.objective == VALUE_SCALE * first.value


def test_moves_when_worth_it():
    # OLD (priority 1) sits on OLD-0 at t=0. NEW (priority 5) has one slot, t=5, which conflicts
    # with OLD-0. OLD has a second slot at t=600. Moving OLD costs 1 and gains 2 * 10.
    orders = [order("OLD", 1), order("NEW", 5)]
    opps = [opp("OLD", 0.0, k=0), opp("OLD", 600.0, k=1), opp("NEW", 5.0)]
    i = inp(orders, opps, previous={"OLD": "OLD-0"})
    res = solve_cpsat(i, workers=1)
    assert res.status == "OPTIMAL"
    assert res.assignments["NEW"].opportunity_id == "NEW-0"
    assert res.assignments["OLD"].opportunity_id == "OLD-1"
    assert res.value == 11
    assert res.objective == VALUE_SCALE * 11 - MOVE_PENALTY
    assert res.best_bound == pytest.approx(res.objective)
    assert validate(res, i) == []


def test_stays_when_move_gains_nothing():
    # OLD can sit on either slot; nothing else wants OLD-0, so it stays.
    orders = [order("OLD", 1)]
    opps = [opp("OLD", 600.0, k=0), opp("OLD", 0.0, k=1)]
    res = solve_cpsat(inp(orders, opps, previous={"OLD": "OLD-0"}), workers=1)
    assert res.assignments["OLD"].opportunity_id == "OLD-0"
    assert res.status == "OPTIMAL"
    assert res.objective == VALUE_SCALE * 1
    assert res.best_bound == pytest.approx(res.objective)


def test_previous_opportunity_gone_counts_as_moved():
    orders = [order("A", 2)]
    res = solve_cpsat(inp(orders, [opp("A", 0.0)], previous={"A": "A-vanished"}), workers=1)
    assert res.assignments["A"].opportunity_id == "A-0"
    assert res.objective == VALUE_SCALE * 2 - MOVE_PENALTY


def test_frozen_never_moves():
    # LOW is frozen and conflicts with HIGH's only slot: LOW stays even though HIGH is worth more.
    orders = [order("LOW", 1), order("HIGH", 5)]
    opps = [opp("LOW", 0.0, k=0), opp("LOW", 600.0, k=1), opp("HIGH", 5.0)]
    i = inp(orders, opps, previous={"LOW": "LOW-0"}, frozen={"LOW"})
    res = solve_cpsat(i, workers=1)
    assert res.assignments["LOW"].opportunity_id == "LOW-0"
    assert "HIGH" not in res.assignments
    assert validate(res, i) == []


@settings(HYPOTHESIS, max_examples=40)
@given(solve_inputs())
def test_frozen_never_moves_random(i):
    res = solve_cpsat(i, workers=1)
    for oid in i.frozen:
        assert res.assignments[oid].opportunity_id == i.previous[oid]
    assert validate(res, i) == []
    assert_bound_matches_if_optimal(res)


def test_frozen_missing_opportunity_raises():
    i = inp([order("A")], [opp("A", 0.0)], previous={"A": "gone"}, frozen={"A"})
    with pytest.raises(ValueError, match="opportunity list"):
        solve_cpsat(i, workers=1)


def _big_instance(n_orders: int = 300, seed: int = 11) -> SolveInput:
    """Deterministic contended instance: 6 satellites over 12 h, 1 to 6 opportunities per order.

    About 36 revolution slots of 6 for 300 orders, so the revolution cap and conflicts both bind
    and the greedy order leaves value on the table.
    """
    rng = random.Random(seed)
    span = 12 * 3600.0
    sats = [f"SAT-{k:02d}" for k in range(1, 7)]
    orders: list[OrderSpec] = []
    opps: dict[str, list[Opportunity]] = {}
    for n in range(n_orders):
        oid = f"ORD-{n:03d}"
        orders.append(OrderSpec(oid, oid, Target(0.0, 0.0), T0, T0 + span, rng.randint(1, 5)))
        opps[oid] = []
        for k in range(rng.randint(1, 6)):
            start = T0 + rng.uniform(0.0, span)
            opps[oid].append(
                Opportunity(
                    id=f"{oid}-o{k}",
                    order_id=oid,
                    sat_id=rng.choice(sats),
                    start_s=start,
                    end_s=start + COLLECTION_S,
                    off_nadir_deg=rng.uniform(0.0, 30.0),
                    los=_los(rng.uniform(-30.0, 30.0)),
                    rev=int((start - T0) // 5900.0),
                )
            )
    return SolveInput(orders, opps, {}, set(), T0)


def test_fill_pass_leaves_no_free_slot_under_tiny_limit():
    # With a 1 ms limit CP-SAT may return a solution or nothing; nothing goes through the
    # fallback. Either way the result must be valid and leave no order out that still fits.
    i = _big_instance()
    res = solve_cpsat(i, time_limit_s=0.001, workers=1)
    assert validate(res, i) == []
    assert res.status in ("OPTIMAL", "FEASIBLE")
    placement = Placement()
    by_id = {o.id: o for opps in i.opportunities.values() for o in opps}
    for a in res.assignments.values():
        placement.place(by_id[a.opportunity_id])
    for o in i.orders:
        if o.id in res.assignments:
            continue
        assert not any(placement.can_place(p) for p in i.opportunities[o.id]), o.id


def test_big_instance_beats_greedy_and_proves_optimal_on_one_worker():
    # One worker is the hosted setting; the live time limit must be enough to prove optimality.
    i = _big_instance()
    res = solve_cpsat(i, time_limit_s=5.0, workers=1)
    assert validate(res, i) == []
    assert res.status == "OPTIMAL"
    assert res.value > solve_greedy(i).value
    assert res.best_bound == pytest.approx(res.objective)
    assert res.best_bound is not None and res.objective <= res.best_bound + 1e-6


def test_deterministic_with_one_worker():
    i = _big_instance(120, seed=3)
    a = solve_cpsat(i, time_limit_s=2.0, workers=1)
    b = solve_cpsat(i, time_limit_s=2.0, workers=1)
    assert a.assignments == b.assignments and a.objective == b.objective


def test_resolve_workers(monkeypatch):
    monkeypatch.delenv("SOLVER_WORKERS", raising=False)
    monkeypatch.delenv("VERCEL", raising=False)
    assert resolve_workers(None) == 8
    assert resolve_workers(3) == 3
    monkeypatch.setenv("VERCEL", "1")
    assert resolve_workers(None) == 1
    monkeypatch.setenv("SOLVER_WORKERS", "4")
    assert resolve_workers(None) == 4


def test_unknown_falls_back_to_hint_then_fills(monkeypatch):
    # No solver solution and an empty greedy hint: the fill pass alone must place every order
    # that still fits (with no previous slots it matches greedy), and no bound is reported.
    import planner.solve_cpsat as mod

    i = _big_instance()
    empty = solve_greedy(SolveInput(i.orders, {}, {}, set(), i.now_s))
    assert empty.assignments == {}
    monkeypatch.setattr(mod, "solve_greedy", lambda _inp: empty)
    with solver_finds_nothing():
        res = mod.solve_cpsat(i, workers=1)
    assert res.status == "FEASIBLE"
    assert validate(res, i) == []
    assert res.value == solve_greedy(i).value
    assert res.best_bound is None


def test_previous_order_not_in_input_counts_as_moved():
    # GHOST was scheduled before but is not in this solve: it counts as moved, in the model too,
    # so a proven optimum reports no gap between objective and bound.
    i = inp([order("A", 2)], [opp("A", 0.0)], previous={"A": "A-0", "GHOST": "x"})
    res = solve_cpsat(i, workers=1)
    assert res.status == "OPTIMAL"
    assert res.objective == VALUE_SCALE * 2 - MOVE_PENALTY
    assert res.best_bound == pytest.approx(res.objective)


def test_fallback_keeps_previous_slot_greedy_would_move():
    # A was on A-1 (t=600). Greedy takes the earliest slot, A-0, which would be a move. When the
    # solver finds nothing, the previous-first candidate keeps A on A-1 and wins on objective.
    orders = [order("A", 3)]
    opps = [opp("A", 0.0, k=0), opp("A", 600.0, k=1)]
    i = inp(orders, opps, previous={"A": "A-1"})
    assert solve_greedy(i).assignments["A"].opportunity_id == "A-0"
    with solver_finds_nothing():
        res = solve_cpsat(i, workers=1)
    assert res.status == "FEASIBLE" and res.best_bound is None
    assert res.assignments["A"].opportunity_id == "A-1"
    assert res.objective == VALUE_SCALE * 4
    assert validate(res, i) == []


def test_fallback_takes_greedy_candidate_when_it_scores_higher_and_fill_keeps_previous(
    monkeypatch,
):
    # One satellite, same line of sight. H (p5) at t=5 overlaps L-0 (t=0), L's previous slot.
    # L also has L-1 (t=600). M (p2) was on M-1 (t=1800); M-0 (t=1200) is earlier and free.
    # The hint holds only H, standing in for a partial time-limited solution.
    # Candidate (a), hint + fill: H, then M keeps M-1 (previous first), L moves to L-1: 2*13-1.
    # Candidate (b), previous first: L-0 and M-1, then H does not fit: 2*3. (a) wins.
    import planner.solve_cpsat as mod

    orders = [order("H", 5), order("L", 1), order("M", 2)]
    opps = [
        opp("H", 5.0),
        opp("L", 0.0, k=0),
        opp("L", 600.0, k=1),
        opp("M", 1200.0, k=0),
        opp("M", 1800.0, k=1),
    ]
    i = inp(orders, opps, previous={"L": "L-0", "M": "M-1"})
    h = opps[0]
    partial = SolveResult(
        "GREEDY",
        "FEASIBLE",
        {"H": Assignment("H", h.id, h.sat_id, h.start_s, h.end_s, h.off_nadir_deg)},
        10,
        None,
        None,
        0.0,
    )
    monkeypatch.setattr(mod, "solve_greedy", lambda _inp: partial)
    with solver_finds_nothing():
        res = mod.solve_cpsat(i, workers=1)
    assert {k: a.opportunity_id for k, a in res.assignments.items()} == {
        "H": "H-0",
        "L": "L-1",
        "M": "M-1",
    }
    assert res.objective == VALUE_SCALE * 13 - MOVE_PENALTY
    assert validate(res, i) == []


@settings(HYPOTHESIS, max_examples=60)
@given(solve_inputs())
def test_fallback_never_worse_than_greedy(i):
    greedy = solve_greedy(i)
    with solver_finds_nothing():
        res = solve_cpsat(i, workers=1)
    assert validate(res, i) == []
    assert res.status == "FEASIBLE" and res.best_bound is None
    assert res.objective >= greedy.objective
    for oid in i.frozen:
        assert res.assignments[oid].opportunity_id == i.previous[oid]


# Live size and time budget --------------------------------------------------------------------


def _contended():
    orders = [order("A", 5), order("B", 3), order("C", 1)]
    opps = [opp("A", 0), opp("B", 5, k=0), opp("B", 2000, k=1), opp("C", 10)]
    return inp(orders, opps)


@pytest.mark.parametrize(
    "limits",
    [
        {"max_opportunities": 3},
        {"max_pair_candidates": 1},
        {"build_deadline_s": 0.0},  # already passed when the model would be built
    ],
)
def test_too_large_skips_the_model_and_uses_the_greedy_fallback(limits):
    i = _contended()
    with mock.patch.object(cp_model, "CpModel", side_effect=AssertionError("model built")):
        res = solve_cpsat(i, **limits)
    assert (res.solver, res.status, res.best_bound) == ("CPSAT", "TOO_LARGE", None)
    greedy = solve_greedy(i)
    assert res.value >= greedy.value
    assert validate(res, i) == []  # still a feasible plan


def test_within_the_limits_the_model_is_solved():
    res = solve_cpsat(
        _contended(), max_opportunities=4, max_pair_candidates=100, build_deadline_s=math.inf
    )
    assert res.status == "OPTIMAL"


def test_pair_candidates_bound_the_conflict_pairs():
    from planner.conflicts import conflict_pairs, pair_candidates

    opps = [opp("A", 0), opp("B", 5), opp("C", 10), opp("D", 400), opp("E", 1, sat="SAT-02")]
    assert pair_candidates(opps) == 3  # A-B, A-C, B-C; D is too far, E on another satellite
    assert pair_candidates(opps) >= len(conflict_pairs(opps))
