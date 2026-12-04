from __future__ import annotations

import copy
from dataclasses import fields, replace

import numpy as np
import pytest

from planner import dryrun, pipeline
from planner.model import OrderSpec, OrderState, Target
from planner.params import FROZEN_WINDOW_S
from tests.planner import preset

NOW = preset.ANCHOR_S + 9 * 3600.0


@pytest.fixture(scope="module", autouse=True)
def one_worker():
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("SOLVER_WORKERS", "1")
        yield


@pytest.fixture(scope="module")
def planned():
    """A sandbox at NOW after one plan run: orders, states carried from the decisions."""
    _o, opps, diags = preset.preset()
    orders, states = preset.sandbox(NOW)
    out = pipeline.plan(orders, states, opps, diags, preset.fleet(), NOW)
    carried = {
        oid: OrderState(oid, d.status, d.opportunity_id, d.reason)
        for oid, d in out.decisions.items()
    }
    return orders, carried, opps, diags, out


def ask(candidate: OrderSpec, planned):
    orders, states, opps, diags, _out = planned
    return dryrun.can_we_take(
        candidate, orders, states, opps, diags, preset.fleet(), preset.ephemeris(), NOW
    )


def _clash_with(planned) -> tuple[OrderSpec, str]:
    """A priority-5 candidate whose only slots clash with a planned, unfrozen collection."""
    orders, _states, _opps, _diags, out = planned
    by_id = {o.id: o for o in orders}
    for a in sorted(out.cpsat.assignments.values(), key=lambda a: a.start_s):
        o = by_id[a.order_id]
        if a.start_s < NOW + 2 * FROZEN_WINDOW_S or o.priority == 5:
            continue
        cand = replace(
            o,
            id="CAND",
            name="Candidate",
            priority=5,
            window_start_s=a.start_s - 10.0,
            window_end_s=a.start_s + 25.0,
        )
        return cand, a.order_id
    raise AssertionError("no unfrozen collection to clash with")


def test_dry_run_yes(planned):
    orders, states, _opps, _diags, out = planned
    # A planned order's target, asked for again over the next day: other passes are free.
    assert any(s.status == "SCHEDULED" for s in states.values())
    by_id = {o.id: o for o in orders}
    a = min(
        (a for a in out.cpsat.assignments.values() if a.start_s > NOW + 2 * FROZEN_WINDOW_S),
        key=lambda a: a.start_s,
    )
    cand = replace(
        by_id[a.order_id],
        id="CAND",
        name="Candidate",
        priority=5,
        window_start_s=a.start_s + 600.0,
        window_end_s=a.start_s + 600.0 + 24 * 3600.0,
    )
    ans = ask(cand, planned)
    assert ans.verdict == "YES"
    assert ans.assignment is not None and ans.assignment.order_id == "CAND"
    assert ans.moved == [] and ans.bumped == []
    assert ans.reason.code == "SCHEDULED"


def test_dry_run_yes_with_moves(planned):
    cand, victim = _clash_with(planned)
    ans = ask(cand, planned)
    assert ans.verdict == "YES_WITH_MOVES"
    assert ans.assignment is not None
    assert victim in ans.moved + ans.bumped
    assert set(ans.moved).isdisjoint(ans.bumped)
    assert "CAND" not in ans.moved + ans.bumped
    assert ans.reason.code == "SCHEDULED"


def test_dry_run_no_dark(planned):
    tgt, t = preset.night_overhead(NOW + 2 * FROZEN_WINDOW_S)
    cand = OrderSpec("CAND", "Candidate", tgt, t - 1800.0, t + 1800.0, 5)
    ans = ask(cand, planned)
    assert ans.verdict == "NO"
    assert ans.assignment is None
    assert ans.moved == [] and ans.bumped == []
    assert ans.reason.code == "REJECTED_DARK"


def test_dry_run_no_access():
    cand = OrderSpec("CAND", "Candidate", Target(89.5, 0.0), NOW, NOW + 86400.0, 5)
    _o, opps, diags = preset.preset()
    ans = dryrun.can_we_take(cand, [], {}, opps, diags, preset.fleet(), preset.ephemeris(), NOW)
    assert (ans.verdict, ans.reason.code) == ("NO", "REJECTED_NO_ACCESS")


def test_dry_run_rejects_duplicate_id(planned):
    orders = planned[0]
    with pytest.raises(ValueError, match="already"):
        ask(replace(orders[0], priority=5), planned)


def _eph_equal(a, b) -> bool:
    return all(np.array_equal(getattr(a, f.name), getattr(b, f.name)) for f in fields(a))


def test_dry_run_is_pure(planned):
    orders, states, opps, diags, _out = planned
    cand, _victim = _clash_with(planned)
    fleet, eph = preset.fleet(), preset.ephemeris()
    before = copy.deepcopy((cand, orders, states, opps, diags, fleet))
    eph_before = copy.deepcopy(eph)
    first = dryrun.can_we_take(cand, orders, states, opps, diags, fleet, eph, NOW)
    assert (cand, orders, states, opps, diags, fleet) == before
    assert _eph_equal(eph, eph_before)
    assert "CAND" not in states and "CAND" not in opps and "CAND" not in diags
    assert all(o.id != "CAND" for o in orders)
    again = dryrun.can_we_take(cand, orders, states, opps, diags, fleet, eph, NOW)
    assert (again.verdict, again.moved, again.bumped) == (first.verdict, first.moved, first.bumped)


def test_no_answer_is_true_of_the_full_window(planned):
    # The candidate's window began two hours before now and its only access is in that past
    # part, so the NO must speak of the part that was planned, not "during the window".
    from planner import access
    from tests.planner import oracle

    orders, _states, opps, diags, _out = planned
    polar = OrderSpec("CAND", "Candidate", Target(89.5, 10.0), NOW - 7200.0, NOW + 6 * 3600.0, 3)
    answer = ask(polar, planned)
    assert answer.verdict == "NO"
    full_opps, full_diag = access.order_access(
        polar, preset.fleet(), preset.ephemeris(), (preset.ANCHOR_S, preset.SPAN_END_S)
    )
    from planner.model import Decision

    d = Decision("CAND", "REJECTED", None, answer.reason, True)
    ctx = oracle.PlanContext(NOW, pipeline.default_horizon_end(NOW), {})
    assert oracle.problems(d, polar, full_opps, full_diag, ctx) == []
    assert "from " in answer.reason.text
