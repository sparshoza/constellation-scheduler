"""Every reason is true of the order's whole stored window, not only of the planned slice.

The plan covers [now, min(now + HORIZON_H, preset span end)], but preset windows run past it and
can start before now. The oracle in tests/planner/oracle.py checks each sentence against the
unwindowed opportunities and pass records over the order's full window.
"""

from __future__ import annotations

from collections import Counter

import pytest

from planner import pipeline
from planner.model import OrderState
from tests.planner import oracle, preset

OFFSETS_H = (1, 15, 20)


@pytest.fixture(scope="module", autouse=True)
def one_worker():
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("SOLVER_WORKERS", "1")
        yield


def _horizon_end(now: float) -> float:
    return min(pipeline.default_horizon_end(now), preset.SPAN_END_S)


def _plan(orders, states, now, defer):
    _o, opps, diags = preset.preset()
    end = _horizon_end(now)
    out = pipeline.plan(
        orders,
        states,
        opps,
        diags,
        preset.fleet(),
        now,
        horizon_end_s=end,
        defer_past_horizon=defer,
    )
    return out, oracle.context(now, end, out.cpsat.assignments, opps)


def _report(found, decisions) -> str:
    codes = Counter(decisions[oid].reason.code for oid in found)
    sample = sorted(found.items())[:5]
    return f"{len(found)} false reasons by code {dict(codes)}; first: {sample}"


@pytest.mark.parametrize("defer", [True, False])
@pytest.mark.parametrize("offset_h", OFFSETS_H)
def test_fresh_sandbox_reasons_hold_over_the_full_window(offset_h, defer):
    _o, opps, diags = preset.preset()
    now = preset.ANCHOR_S + offset_h * 3600.0
    orders, states = preset.sandbox(now)
    out, ctx = _plan(orders, states, now, defer)
    found = oracle.check_all(out.decisions, orders, opps, diags, ctx)
    rejected = sum(1 for d in out.decisions.values() if d.status == "REJECTED")
    assert not found, f"{rejected} rejected; " + _report(found, out.decisions)
    waiting = [d for d in out.decisions.values() if d.status == "SUBMITTED"]
    by_id = {o.id: o for o in orders}
    if defer:
        # Every order left waiting runs past the horizon; at +1 h many do.
        assert all(by_id[d.order_id].window_end_s > ctx.horizon_end_s for d in waiting)
        assert waiting and {d.reason.code for d in waiting} == {"PAST_HORIZON"}
    else:
        assert not waiting
        assert any("plan horizon" in d.reason.text for d in out.decisions.values())


@pytest.mark.parametrize("defer", [True, False])
def test_windows_that_began_before_now_are_scoped(defer):
    # The preset's own windows, not clipped to now: many began before the plan does.
    orders0, opps, diags = preset.preset()
    now = preset.ANCHOR_S + 15 * 3600.0
    orders = [o for o in orders0 if o.window_end_s > now]
    states = {o.id: OrderState(o.id, "SUBMITTED", None, None) for o in orders}
    out, ctx = _plan(orders, states, now, defer)
    found = oracle.check_all(out.decisions, orders, opps, diags, ctx)
    assert not found, _report(found, out.decisions)
    assert any("from " in d.reason.text for d in out.decisions.values())


@pytest.mark.parametrize("defer", [True, False])
def test_replan_later_reasons_hold_over_the_full_window(defer):
    # Seeded at +1 h, planned, planned again at +15 h: every window that began at +1 h now
    # starts before the plan does. Carried reasons are checked against the plan that set them.
    _o, opps, diags = preset.preset()
    now1 = preset.ANCHOR_S + 3600.0
    orders, states = preset.sandbox(now1)
    first, ctx1 = _plan(orders, states, now1, defer)
    now2 = preset.ANCHOR_S + 15 * 3600.0
    states2 = {
        oid: OrderState(oid, d.status, d.opportunity_id, d.reason)
        for oid, d in first.decisions.items()
    }
    second, ctx2 = _plan(orders, states2, now2, defer)
    by_id = {o.id: o for o in orders}
    found = {}
    for oid, d in second.decisions.items():
        carried = d.reason == first.decisions[oid].reason
        ctx = ctx1 if carried else ctx2
        errs = oracle.problems(d, by_id[oid], opps[oid], diags[oid], ctx)
        if errs:
            found[oid] = errs
    assert not found, _report(found, second.decisions)
