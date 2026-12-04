from __future__ import annotations

from dataclasses import replace

import pytest
from hypothesis import HealthCheck, event, given, settings
from hypothesis import strategies as st

from planner.explain import check_reason, decide, summary
from planner.lifecycle import next_status
from planner.model import (
    AccessDiagnostics,
    Decision,
    Opportunity,
    OrderSpec,
    OrderState,
    PassRecord,
    Reason,
    SolveInput,
    SolveResult,
)
from planner.params import COLLECTION_S
from planner.solve_cpsat import solve_cpsat
from tests.planner._reasons_helpers import (
    FLEET,
    at,
    dark,
    diags_for,
    lit,
    make_inp,
    opp,
    order,
    result_of,
    run,
    submitted,
)
from tests.planner.strategies import BASE_S, SATS, opportunities_for, solve_inputs

# One test per reason code ------------------------------------------------------------------


def test_scheduled():
    a = opp("A", at(14, 2, 30), deg=12.4)
    inp = make_inp([order("A")], [a])
    out, _ = run(inp, submitted("A"), [a])
    d = out["A"]
    assert (d.status, d.opportunity_id, d.changed) == ("SCHEDULED", "A-0", True)
    assert d.reason.code == "SCHEDULED"
    assert d.reason.facts == {
        "opportunity_id": "A-0",
        "sat_id": "SAT-07",
        "start_s": a.start_s,
        "off_nadir_deg": 12.4,
    }
    assert d.reason.text == "Scheduled on SAT-07 at Thu 14:02 UTC, 12° off-nadir."


def test_scheduled_on_another_day_names_the_weekday():
    a = opp("A", at(9, 12, day=1), deg=7.6)
    inp = make_inp([order("A")], [a])
    out, _ = run(inp, submitted("A"), [a])
    assert out["A"].reason.text == "Scheduled on SAT-07 at Fri 09:12 UTC, 8° off-nadir."


def test_frozen():
    a = opp("A", at(14, 2))
    inp = make_inp([order("A")], [a], previous={"A": a.id}, frozen={"A"}, now=at(13, 30))
    old = Reason("SCHEDULED", {}, "Scheduled on SAT-07 at Thu 14:02 UTC, 12° off-nadir.")
    out, _ = run(inp, {"A": OrderState("A", "MOVED", a.id, old)}, [a])
    d = out["A"]
    assert (d.status, d.opportunity_id, d.changed) == ("MOVED", "A-0", False)
    assert d.reason.code == "FROZEN"
    assert d.reason.facts == {
        "opportunity_id": "A-0",
        "sat_id": "SAT-07",
        "start_s": a.start_s,
        "started": False,
    }
    assert d.reason.text == "Locked: collection starts within the hour on SAT-07 at Thu 14:02 UTC."


def test_frozen_collection_already_started():
    # "Starts within the hour" would not be true for a collection that began before now.
    a = opp("A", at(13, 10))
    inp = make_inp([order("A")], [a], previous={"A": a.id}, frozen={"A"}, now=at(13, 30))
    old = Reason("SCHEDULED", {}, "x")
    out, _ = run(inp, {"A": OrderState("A", "SCHEDULED", a.id, old)}, [a])
    d = out["A"]
    assert d.status == "SCHEDULED" and d.reason.code == "FROZEN"
    assert d.reason.facts["started"] is True
    assert d.reason.text == "Locked: collection started on SAT-07 at Thu 13:10 UTC."


def test_moved_by_order():
    old0 = opp("ORD-090", at(14, 2), k=0)
    old1 = opp("ORD-090", at(16, 40), sat="SAT-02", k=1, rev=1)
    new = opp("ORD-201", at(14, 1, 50))  # ends 14:02:05, 10 s settle: clashes with 14:02
    inp = make_inp(
        [order("ORD-090", 1), order("ORD-201", 5)], [old0, old1, new], {"ORD-090": old0.id}
    )
    states = {
        "ORD-090": OrderState("ORD-090", "SCHEDULED", old0.id, Reason("SCHEDULED", {}, "x")),
        **submitted("ORD-201"),
    }
    out, _ = run(inp, states, [old1, new])
    d = out["ORD-090"]
    assert (d.status, d.opportunity_id, d.changed) == ("MOVED", "ORD-090-1", True)
    assert d.reason.code == "MOVED_BY_ORDER"
    assert d.reason.facts == {
        "opportunity_id": "ORD-090-1",
        "sat_id": "SAT-02",
        "start_s": old1.start_s,
        "previous_opportunity_id": "ORD-090-0",
        "previous_sat_id": "SAT-07",
        "previous_start_s": old0.start_s,
        "blocker_order_id": "ORD-201",
        "blocker_priority": 5,
        "blocker_kind": "conflict",
        "blocker_start_s": new.start_s,
    }
    assert d.reason.text == (
        "Moved to SAT-02 at Thu 16:40 UTC: ORD-201 (priority 5) now collects on SAT-07 at "
        "Thu 14:01 UTC, too close to the Thu 14:02 slot."
    )
    assert out["ORD-201"].reason.code == "SCHEDULED"
    # Claiming the old slot was free while ORD-201 holds it is caught.
    plan_facts = {k: d.reason.facts[k] for k in ("opportunity_id", "sat_id", "start_s")}
    plan_facts["previous_opportunity_id"] = "ORD-090-0"
    text = "Moved to SAT-02 at Thu 16:40 UTC to fit more orders overall."
    lie = replace(d, reason=Reason("MOVED_PLAN", plan_facts, text))
    assert check_reason(lie, inp, result_of(inp, [old1, new]), diags_for(inp))


def _full_rev(prefix: str, priorities: list[int]) -> tuple[list[OrderSpec], list[Opportunity]]:
    """Six orders on SAT-07 revolution 0, ten minutes apart from 15:00, none near 14:02."""
    orders = [order(f"{prefix}{i}", p) for i, p in enumerate(priorities)]
    opps = [opp(o.id, at(15, 10 * i), rev=0) for i, o in enumerate(orders)]
    return orders, opps


def test_moved_by_order_rev_full_names_highest_value_lowest_id():
    fill_orders, fill = _full_rev("ORD-3", [2, 5, 1, 5, 3, 4])  # ORD-31 and ORD-33 tie at 5
    old0 = opp("ORD-090", at(14, 2), k=0, rev=0)
    old1 = opp("ORD-090", at(16, 40), sat="SAT-02", k=1, rev=1)
    orders = [order("ORD-090", 1), *fill_orders]
    inp = make_inp(orders, [old0, old1, *fill], {"ORD-090": old0.id})
    states = {
        "ORD-090": OrderState("ORD-090", "SCHEDULED", old0.id, Reason("SCHEDULED", {}, "x")),
        **submitted(*(o.id for o in fill_orders)),
    }
    out, _ = run(inp, states, [old1, *fill])
    d = out["ORD-090"]
    assert d.reason.code == "MOVED_BY_ORDER"
    assert d.reason.facts["blocker_order_id"] == "ORD-31"
    assert d.reason.facts["blocker_kind"] == "rev_full"
    assert d.reason.text == (
        "Moved to SAT-02 at Thu 16:40 UTC: the SAT-07 orbit holding the Thu 14:02 slot is full "
        "(ORD-31, priority 5)."
    )


def test_moved_plan_when_old_slot_is_free():
    old0 = opp("A", at(14, 2), k=0)
    old1 = opp("A", at(16, 40), sat="SAT-02", k=1)
    inp = make_inp([order("A")], [old0, old1], {"A": old0.id})
    states = {"A": OrderState("A", "SCHEDULED", old0.id, Reason("SCHEDULED", {}, "x"))}
    out, _ = run(inp, states, [old1])
    d = out["A"]
    assert (d.status, d.changed) == ("MOVED", True)
    assert d.reason.code == "MOVED_PLAN"
    assert d.reason.facts == {
        "opportunity_id": "A-1",
        "sat_id": "SAT-02",
        "start_s": old1.start_s,
        "previous_opportunity_id": "A-0",
    }
    assert d.reason.text == "Moved to SAT-02 at Thu 16:40 UTC to fit more orders overall."


def test_moved_plan_when_old_opportunity_is_gone():
    a1 = opp("A", at(16, 40), sat="SAT-02", k=1)
    inp = make_inp([order("A")], [a1], {"A": "A-0"})
    states = {"A": OrderState("A", "MOVED", "A-0", Reason("MOVED_PLAN", {}, "x"))}
    out, _ = run(inp, states, [a1])
    assert out["A"].reason.code == "MOVED_PLAN"
    assert out["A"].reason.facts["previous_opportunity_id"] == "A-0"


def test_move_is_never_blamed_on_the_order_itself():
    # The new slot sits right after the old one on the same satellite, so it conflicts with it,
    # but the order cannot be the one holding its own old slot.
    old0 = opp("A", at(14, 2), k=0)
    old1 = opp("A", at(14, 2, 10), k=1)
    inp = make_inp([order("A")], [old0, old1], {"A": old0.id})
    states = {"A": OrderState("A", "SCHEDULED", old0.id, Reason("SCHEDULED", {}, "x"))}
    out, _ = run(inp, states, [old1])
    assert out["A"].reason.code == "MOVED_PLAN"


def test_rejected_no_access():
    inp = make_inp([order("A"), order("B", max_off=27.5)], [])
    diags = {"A": AccessDiagnostics(()), "B": AccessDiagnostics(())}
    out, _ = run(inp, submitted("A", "B"), [], diags)
    d = out["A"]
    assert (d.status, d.opportunity_id, d.changed) == ("REJECTED", None, True)
    assert d.reason.code == "REJECTED_NO_ACCESS"
    assert d.reason.facts == {"max_off_nadir_deg": 30.0, "geometric_passes": 0}
    assert d.reason.text == "Rejected: no satellite passes within 30° off-nadir during the window."
    assert out["B"].reason.text == (
        "Rejected: no satellite passes within 27.5° off-nadir during the window."
    )


def test_rejected_dark():
    inp = make_inp([order("A")], [])
    diags = {"A": dark(3)}
    out, _ = run(inp, submitted("A"), [], diags)
    d = out["A"]
    assert d.status == "REJECTED"
    assert d.reason.code == "REJECTED_DARK"
    assert d.reason.facts == {"geometric_passes": 3, "daylight_passes": 0}
    assert d.reason.text == (
        "Rejected: the target is in darkness at every collection slot in the window."
    )


# The planned interval: reasons claim only what the plan covered ------------------------------


def _scoped(inp: SolveInput, horizon_end_s: float) -> SolveInput:
    return replace(inp, horizon_end_s=horizon_end_s)


def test_no_access_names_the_plan_start_when_the_window_began_before_now():
    early = replace(order("A"), window_start_s=at(9, 0))  # began at 09:00, plan runs at 13:00
    inp = make_inp([early], [])
    diags = {"A": AccessDiagnostics(())}
    out, _ = run(inp, submitted("A"), [], diags)
    d = out["A"]
    assert d.reason.facts == {"max_off_nadir_deg": 30.0, "geometric_passes": 0, "from_s": at(13, 0)}
    assert d.reason.text == (
        "Rejected: no satellite passes within 30° off-nadir from Thu 13:00 UTC to the end of "
        "the window."
    )


@pytest.mark.parametrize("defer", [True, False])
def test_window_past_the_horizon_waits_or_is_rejected_for_the_planned_part(defer):
    end = at(18, 0)  # horizon ends Thu 18:00, the window runs to Sun 00:00
    inp = _scoped(make_inp([order("A")], []), end)
    diags = {"A": dark(2)}
    res = result_of(inp, [])
    d = decide(inp, submitted("A"), res, diags, FLEET, defer_past_horizon=defer)["A"]
    assert check_reason(d, inp, res, diags) == []
    if defer:
        assert (d.status, d.opportunity_id, d.changed) == ("SUBMITTED", None, False)
        assert d.reason.code == "PAST_HORIZON"
        assert d.reason.facts == {"horizon_end_s": end}
        assert d.reason.text == (
            "Not decided yet: the window runs past the plan horizon, which ends Thu 18:00 UTC."
        )
    else:
        assert (d.status, d.reason.code) == ("REJECTED", "REJECTED_DARK")
        assert d.reason.facts == {"geometric_passes": 2, "daylight_passes": 0, "to_s": end}
        assert d.reason.text == (
            "Rejected: the target is in darkness at every collection slot in the window up to "
            "the end of the plan horizon, Thu 18:00 UTC."
        )


def test_waiting_reason_is_set_again_with_the_new_horizon_end():
    old = Reason("PAST_HORIZON", {"horizon_end_s": at(18, 0)}, "old")
    inp = _scoped(make_inp([order("A")], []), at(20, 0))
    res = result_of(inp, [])
    states = {"A": OrderState("A", "SUBMITTED", None, old)}
    d = decide(inp, states, res, {"A": AccessDiagnostics(())}, FLEET, defer_past_horizon=True)
    assert d["A"].reason.facts == {"horizon_end_s": at(20, 0)}
    assert d["A"].changed is False


def test_waiting_needs_a_window_past_the_horizon():
    inp = _scoped(make_inp([order("A")], []), at(18, 0))
    res = result_of(inp, [])
    text = "Not decided yet: the window runs past the plan horizon, which ends Thu 18:00 UTC."
    d = Decision(
        "A", "SUBMITTED", None, Reason("PAST_HORIZON", {"horizon_end_s": at(18, 0)}, text), False
    )
    assert check_reason(d, inp, res, {"A": AccessDiagnostics(())}) == []
    inside = _scoped(make_inp([replace(order("A"), window_end_s=at(17, 0))], []), at(18, 0))
    errs = check_reason(d, inside, result_of(inside, []), {"A": AccessDiagnostics(())})
    assert any("inside the horizon" in e for e in errs)


def test_taken_and_bumped_name_both_clipped_edges():
    a0 = opp("A", at(14, 2))
    new = opp("ORD-201", at(14, 1, 50))
    a_order = replace(order("A", 1), window_start_s=at(12, 0))
    inp = _scoped(make_inp([a_order, order("ORD-201", 5)], [a0, new], {"A": a0.id}), at(20, 0))
    states = {
        "A": OrderState("A", "SCHEDULED", a0.id, Reason("SCHEDULED", {}, "x")),
        **submitted("ORD-201"),
    }
    res = result_of(inp, [new])
    diags = diags_for(inp)
    out = decide(inp, states, res, diags, FLEET, defer_past_horizon=True)
    d = out["A"]
    assert check_reason(d, inp, res, diags) == []
    # A placed order that loses its slot is rejected (bumped) even while defer is on.
    assert (d.status, d.reason.code) == ("REJECTED", "BUMPED")
    assert d.reason.facts["from_s"] == at(13, 0) and d.reason.facts["to_s"] == at(20, 0)
    assert d.reason.text.endswith(
        "and no other pass fits from Thu 13:00 UTC to the end of the plan horizon, Thu 20:00 UTC."
    )

    x = opp("X", at(14, 2, 5), k=0)
    inp2 = _scoped(
        make_inp([a_order, replace(order("X"), window_start_s=at(12, 0))], [a0, x]), at(20, 0)
    )
    res2 = result_of(inp2, [a0])
    diags2 = diags_for(inp2)
    d2 = decide(inp2, submitted("A", "X"), res2, diags2, FLEET, defer_past_horizon=False)["X"]
    assert check_reason(d2, inp2, res2, diags2) == []
    assert d2.reason.text.startswith(
        "Rejected: the only slot from Thu 13:00 UTC to the end of the plan horizon, "
        "Thu 20:00 UTC, SAT-07 at Thu 14:02 UTC, is too close to A"
    )


def test_check_reason_refuses_an_unscoped_sentence():
    end = at(18, 0)
    inp = _scoped(make_inp([order("A")], []), end)
    diags = {"A": AccessDiagnostics(())}
    res = result_of(inp, [])
    facts = {"max_off_nadir_deg": 30.0, "geometric_passes": 0}
    text = "Rejected: no satellite passes within 30° off-nadir during the window."
    d = Decision("A", "REJECTED", None, Reason("REJECTED_NO_ACCESS", facts, text), True)
    assert check_reason(d, inp, res, diags) != []


def test_rejected_taken():
    # X has two slots. The best (lowest off-nadir) is on SAT-03 Fri 09:12, held by ORD-118
    # (priority 4) and ORD-117 (priority 2); the other is held by ORD-119.
    best = opp("X", at(9, 12, day=1), sat="SAT-03", k=0, deg=4.0)
    other = opp("X", at(11, 0), sat="SAT-05", k=1, deg=20.0)
    b118 = opp("ORD-118", at(9, 11, 50, day=1), sat="SAT-03")
    # ORD-117 clashes with X-0 (20 s apart) but not with ORD-118 (30 s apart).
    b117 = opp("ORD-117", at(9, 12, 20, day=1), sat="SAT-03")
    b119 = opp("ORD-119", at(11, 0, 5), sat="SAT-05")
    orders = [order("X", 3), order("ORD-118", 4), order("ORD-117", 2), order("ORD-119", 1)]
    inp = make_inp(orders, [best, other, b118, b119, b117])
    out, _ = run(inp, submitted("X", "ORD-118", "ORD-117", "ORD-119"), [b118, b117, b119])
    d = out["X"]
    assert (d.status, d.opportunity_id, d.changed) == ("REJECTED", None, True)
    assert d.reason.code == "REJECTED_TAKEN"
    assert d.reason.facts == {
        "slots": 2,
        "blockers": [
            {
                "opportunity_id": "X-1",
                "order_id": "ORD-119",
                "priority": 1,
                "kind": "conflict",
                "start_s": b119.start_s,
            },
            {
                "opportunity_id": "X-0",
                "order_id": "ORD-118",
                "priority": 4,
                "kind": "conflict",
                "start_s": b118.start_s,
            },
        ],
        "best_opportunity_id": "X-0",
        "best_sat_id": "SAT-03",
        "best_start_s": best.start_s,
        "best_blocker_order_id": "ORD-118",
        "best_blocker_priority": 4,
        "best_blocker_kind": "conflict",
        "best_blocker_start_s": b118.start_s,
    }
    assert d.reason.text == (
        "Rejected: all 2 slots are taken. The best one, SAT-03 at Fri 09:12 UTC, "
        "is too close to ORD-118 (priority 4) at Fri 09:11 UTC."
    )


def test_rejected_taken_single_slot_clash():
    x = opp("X", at(9, 12), sat="SAT-03")
    b = opp("ORD-118", at(9, 11, 50), sat="SAT-03")
    inp = make_inp([order("X", 3), order("ORD-118", 4)], [x, b])
    out, _ = run(inp, submitted("X", "ORD-118"), [b])
    assert out["X"].reason.text == (
        "Rejected: the only slot, SAT-03 at Thu 09:12 UTC, is too close to ORD-118 (priority 4) "
        "at Thu 09:11 UTC."
    )


def test_rejected_taken_single_slot_on_full_orbit():
    fill_orders, fill = _full_rev("ORD-3", [2, 5, 1, 4, 3, 4])
    x = opp("X", at(14, 2), rev=0)
    inp = make_inp([order("X", 5), *fill_orders], [x, *fill])
    out, _ = run(inp, submitted("X", *(o.id for o in fill_orders)), fill)
    d = out["X"]
    assert d.reason.code == "REJECTED_TAKEN"
    assert d.reason.facts["best_blocker_kind"] == "rev_full"
    assert d.reason.text == (
        "Rejected: the only slot, SAT-07 at Thu 14:02 UTC, is on a full orbit (ORD-31, priority 5)."
    )


def test_bumped():
    a0 = opp("A", at(14, 2))
    new = opp("ORD-201", at(14, 1, 50))
    inp = make_inp([order("A", 1), order("ORD-201", 5)], [a0, new], {"A": a0.id})
    states = {
        "A": OrderState("A", "SCHEDULED", a0.id, Reason("SCHEDULED", {}, "x")),
        **submitted("ORD-201"),
    }
    out, _ = run(inp, states, [new])
    d = out["A"]
    assert (d.status, d.opportunity_id, d.changed) == ("REJECTED", None, True)
    assert d.reason.code == "BUMPED"
    assert d.reason.facts == {
        "previous_opportunity_id": "A-0",
        "previous_sat_id": "SAT-07",
        "previous_start_s": a0.start_s,
        "blocker_order_id": "ORD-201",
        "blocker_priority": 5,
        "blocker_kind": "conflict",
        "blocker_start_s": new.start_s,
    }
    assert d.reason.text == (
        "Bumped: ORD-201 (priority 5) now collects on SAT-07 at Thu 14:01 UTC, too close to the "
        "Thu 14:02 slot, and no other pass fits."
    )


def test_bumped_by_full_orbit():
    fill_orders, fill = _full_rev("ORD-3", [2, 5, 1, 4, 3, 4])
    a0 = opp("A", at(9, 12, day=1), rev=0)
    inp = make_inp([order("A", 1), *fill_orders], [a0, *fill], {"A": a0.id})
    states = {
        "A": OrderState("A", "MOVED", a0.id, Reason("MOVED_PLAN", {}, "x")),
        **submitted(*(o.id for o in fill_orders)),
    }
    out, _ = run(inp, states, fill)
    d = out["A"]
    assert d.reason.code == "BUMPED"
    assert d.reason.text == (
        "Bumped: the SAT-07 orbit holding the Fri 09:12 slot is full (ORD-31, priority 5) "
        "and no other pass fits."
    )


def test_unassigned_without_old_slot_falls_back_to_access_facts():
    # The previous opportunity is gone (windowed out) and no pass remains: the reason must say
    # what is true now, not blame an order.
    inp = make_inp([order("A")], [], {"A": "A-0"})
    states = {"A": OrderState("A", "SCHEDULED", "A-0", Reason("SCHEDULED", {}, "x"))}
    out, _ = run(inp, states, [], {"A": AccessDiagnostics(())})
    d = out["A"]
    assert (d.status, d.changed) == ("REJECTED", True)
    assert d.reason.code == "REJECTED_NO_ACCESS"
    assert d.reason.facts == {
        "max_off_nadir_deg": 30.0,
        "geometric_passes": 0,
        "previous_opportunity_id": "A-0",
    }


def test_stay_put_keeps_reason_and_is_unchanged():
    a = opp("A", at(18, 0))
    inp = make_inp([order("A")], [a], {"A": a.id})
    old = Reason("SCHEDULED", {"opportunity_id": "A-0"}, "old")
    out = decide(
        inp, {"A": OrderState("A", "SCHEDULED", a.id, old)}, result_of(inp, [a]), {}, FLEET
    )
    assert out["A"] == Decision("A", "SCHEDULED", "A-0", old, False)


def test_diagnostics_must_agree_with_opportunities():
    # Slots exist but the diagnostics say no access, or every pass is dark: refuse, never write
    # NO_ACCESS or DARK while slots exist.
    a0 = opp("A", at(14, 2))
    b0 = opp("B", at(14, 2, 5))
    inp = make_inp([order("A", 1), order("B", 5)], [a0, b0])
    res = result_of(inp, [b0])
    for diag in (AccessDiagnostics(()), dark(2)):
        diags = diags_for(inp, A=diag)
        with pytest.raises(ValueError, match="sunlit passes"):
            decide(inp, submitted("A", "B"), res, diags, FLEET)
    # The other way: a sunlit pass but no slot.
    inp = make_inp([order("A")], [])
    with pytest.raises(ValueError, match="sunlit passes"):
        decide(inp, submitted("A"), result_of(inp, []), {"A": lit([a0])}, FLEET)


def test_greedy_result_never_sets_status():
    a = opp("A", at(14, 2))
    inp = make_inp([order("A")], [a])
    res = replace(result_of(inp, [a]), solver="GREEDY", status="FEASIBLE")
    with pytest.raises(ValueError, match="CP-SAT"):
        decide(inp, submitted("A"), res, diags_for(inp), FLEET)


# check_reason is a real oracle -------------------------------------------------------------


def test_check_reason_catches_untrue_reasons():
    a0 = opp("A", at(14, 2))
    new = opp("ORD-201", at(14, 2, 5))
    inp = make_inp([order("A", 1), order("ORD-201", 5)], [a0, new], {"A": a0.id})
    states = {
        "A": OrderState("A", "SCHEDULED", a0.id, Reason("SCHEDULED", {}, "x")),
        **submitted("ORD-201"),
    }
    out, res = run(inp, states, [new])
    diags = diags_for(inp)
    bumped = out["A"]

    def lie(**kw) -> Decision:
        return replace(bumped, reason=replace(bumped.reason, **kw))

    # Wrong text, wrong blocker, wrong code for the facts, wrong status for the code.
    assert check_reason(lie(text="Bumped: nothing happened."), inp, res, diags)
    facts = {**bumped.reason.facts, "blocker_order_id": "A"}
    assert check_reason(lie(facts=facts), inp, res, diags)
    assert check_reason(lie(code="REJECTED_DARK"), inp, res, diags)
    assert check_reason(replace(bumped, status="MOVED"), inp, res, diags)
    # Right code, facts that do not match the plan.
    taken = Decision("A", "REJECTED", None, Reason("REJECTED_TAKEN", {}, ""), True)
    assert check_reason(taken, inp, res, diags)
    # A SCHEDULED reason for an order the result did not place.
    sched = replace(out["ORD-201"], order_id="A")
    assert check_reason(sched, inp, res, diags)
    # REJECTED_TAKEN while a slot is still free.
    free = make_inp([order("X")], [opp("X", at(15, 0))])
    fres = result_of(free, [])
    taken = Decision("X", "REJECTED", None, Reason("REJECTED_TAKEN", {"slots": 1}, ""), True)
    assert check_reason(taken, free, fres, diags_for(free))


# Summary -----------------------------------------------------------------------------------


def _dec(oid, status, code, changed, facts=None) -> Decision:
    opp_id = None if status == "REJECTED" else f"{oid}-0"
    return Decision(oid, status, opp_id, Reason(code, facts or {}, ""), changed)


def test_summary():
    decisions = {
        "A": _dec("A", "MOVED", "MOVED_PLAN", True),
        "B": _dec("B", "MOVED", "MOVED_BY_ORDER", True),
        "C": _dec("C", "MOVED", "MOVED_PLAN", False),  # moved in an earlier plan
        "D": _dec("D", "REJECTED", "BUMPED", True, {"previous_opportunity_id": "D-0"}),
        "E": _dec("E", "REJECTED", "BUMPED", False, {"previous_opportunity_id": "E-0"}),
        "F": _dec("F", "REJECTED", "REJECTED_TAKEN", True),
    }
    res = SolveResult("CPSAT", "OPTIMAL", {}, 642, 1284, 1284.0, 1834.0)
    assert summary(res, decisions, 152).startswith("CP-SAT scheduled 0 of 152 orders")
    assignments = {f"O{k}": None for k in range(131)}
    res = replace(res, assignments=assignments)
    assert summary(res, decisions, 152) == (
        "CP-SAT scheduled 131 of 152 orders, 642 value points, 2 orders moved, 1 bumped, "
        "solved in 1.8 s (optimal)."
    )


def test_summary_says_when_the_live_solve_was_skipped():
    res = SolveResult("CPSAT", "TOO_LARGE", {"A": None}, 4, 8, None, 2300.0)
    assert summary(res, {}, 300) == (
        "Too large for a live CP-SAT solve, so the greedy fallback scheduled 1 of 300 orders, "
        "4 value points, 0 orders moved, 0 bumped, in 2.3 s."
    )


def test_summary_singular_and_greedy():
    decisions = {
        "A": _dec("A", "MOVED", "MOVED_PLAN", True),
        "B": _dec("B", "REJECTED", "REJECTED_NO_ACCESS", True, {"previous_opportunity_id": "x"}),
    }
    res = SolveResult("GREEDY", "FEASIBLE", {"A": None}, 1, 2, None, 45.0)
    assert summary(res, decisions, 1) == (
        "Greedy scheduled 1 of 1 order, 1 value point, 1 order moved, 1 bumped, "
        "solved in 0.0 s (feasible)."
    )


# The invariant: every order has a reason, and it is true ----------------------------------

HYPOTHESIS = settings(
    deadline=None,
    max_examples=300,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.large_base_example],
)


def _dark_pass(start: float) -> PassRecord:
    return PassRecord("SAT-01", start, start + 60.0, 20.0, (start,), ())


DENSE_FACTOR = 0.05  # squeezes the 4 h span into 12 min
DENSE_REV_S = 720.0  # one revolution per satellite, so the cap of 6 binds


def _squeeze(o: Opportunity) -> Opportunity:
    start = BASE_S + (o.start_s - BASE_S) * DENSE_FACTOR
    rev = int((start - BASE_S) // DENSE_REV_S)
    return replace(o, start_s=start, end_s=start + COLLECTION_S, rev=rev)


@st.composite
def scenarios(draw) -> tuple[SolveInput, dict[str, AccessDiagnostics], bool]:
    """A solve input plus pass diagnostics that agree with it (opportunities iff a lit pass).

    Adds orders with no access at all and orders whose passes are all dark. Half the time
    the instance is dense: every slot squeezed into 12 minutes on one revolution per
    satellite, so slots clash, several orders block one slot, and full revolutions are
    common. Dense instances start an hour before the slots so the frozen window does not
    cover them all.
    """
    base = draw(solve_inputs(max_orders=25, with_previous=False))
    dense = draw(st.booleans())
    orders = list(base.orders)
    opps = dict(base.opportunities)
    now_s = base.now_s
    if dense:
        opps = {oid: [_squeeze(o) for o in items] for oid, items in opps.items()}
        now_s = BASE_S - 3600.0 + (base.now_s - BASE_S) * DENSE_FACTOR
    diags: dict[str, AccessDiagnostics] = {}
    starts = st.floats(min_value=BASE_S, max_value=BASE_S + 4 * 3600.0)
    for o in base.orders:
        extra = [_dark_pass(t) for t in draw(st.lists(starts, max_size=2))]
        diags[o.id] = AccessDiagnostics(lit(opps[o.id]).passes + tuple(extra))
    for k in range(draw(st.integers(min_value=0, max_value=2))):
        oid = f"ORD-9{k}0"
        orders.append(replace(base.orders[0], id=oid, name=oid))
        opps[oid] = []
        diags[oid] = AccessDiagnostics(())
    for k in range(draw(st.integers(min_value=0, max_value=2))):
        oid = f"ORD-9{k}1"
        orders.append(replace(base.orders[0], id=oid, name=oid))
        opps[oid] = []
        n = draw(st.integers(min_value=1, max_value=3))
        diags[oid] = AccessDiagnostics(
            tuple(_dark_pass(t) for t in draw(st.lists(starts, min_size=n, max_size=n)))
        )
    return SolveInput(orders, opps, {}, set(), now_s), diags, dense


def _check_all(decisions, inp, res, diags) -> None:
    for oid, d in decisions.items():
        assert d.reason is not None, oid
        assert check_reason(d, inp, res, diags) == [], (oid, d)


@settings(HYPOTHESIS)
@given(scenarios(), st.data())
def test_every_order_has_a_true_reason(scenario, data):
    inp1, diags1, dense = scenario
    states1 = {o.id: OrderState(o.id, "SUBMITTED", None, None) for o in inp1.orders}
    res1 = solve_cpsat(inp1, time_limit_s=2.0, workers=1)
    dec1 = decide(inp1, states1, res1, diags1, FLEET)
    assert set(dec1) == set(states1)
    _check_all(dec1, inp1, res1, diags1)
    for d in dec1.values():
        event(f"solve 1: {d.reason.code}")

    # Second solve: a high-value order arrives whose slots copy some of solve 1's assignments.
    known = {o.id: o for os in inp1.opportunities.values() for o in os}
    new_id = "ORD-NEW"
    new_opps: list[Opportunity] = []
    if res1.assignments:
        picks = data.draw(
            st.lists(st.sampled_from(sorted(res1.assignments)), min_size=1, max_size=3, unique=True)
        )
        for k, oid in enumerate(picks):
            base = known[res1.assignments[oid].opportunity_id]
            start = base.start_s + data.draw(st.floats(min_value=-5.0, max_value=5.0))
            new_opps.append(
                replace(
                    base,
                    id=f"{new_id}-o{k}",
                    order_id=new_id,
                    start_s=start,
                    end_s=start + COLLECTION_S,
                    off_nadir_deg=data.draw(st.floats(min_value=0.0, max_value=30.0)),
                )
            )
    else:
        new_opps = data.draw(opportunities_for(new_id, data.draw(st.integers(1, 3))))
    new_order = replace(inp1.orders[0], id=new_id, name=new_id, priority=5)

    live = [o for o in inp1.orders if dec1[o.id].status != "REJECTED"]
    previous = {oid: a.opportunity_id for oid, a in res1.assignments.items()}
    step = 300.0 if dense else 3600.0
    now2 = inp1.now_s + data.draw(st.floats(min_value=0.0, max_value=step))
    frozen = {oid for oid, opp_id in previous.items() if known[opp_id].start_s < now2 + 3600.0}
    inp2 = SolveInput(
        [*live, new_order],
        {**inp1.opportunities, new_id: new_opps},
        previous,
        frozen,
        now2,
    )
    diags2 = {**diags1, new_id: lit(new_opps)}
    states2 = {
        oid: OrderState(oid, d.status, d.opportunity_id, d.reason) for oid, d in dec1.items()
    }
    states2[new_id] = OrderState(new_id, "SUBMITTED", None, None)

    res2 = solve_cpsat(inp2, time_limit_s=2.0, workers=1)
    dec2 = decide(inp2, states2, res2, diags2, FLEET)
    assert set(dec2) == set(states2)
    for oid, d in dec2.items():
        event(f"{d.reason.code} changed={d.changed}")
        kind = d.reason.facts.get("blocker_kind") or d.reason.facts.get("best_blocker_kind")
        if kind:
            event(f"{d.reason.code} {kind}")
        prev = states2[oid]
        if prev.status != "REJECTED":
            new_opp = res2.assignments[oid].opportunity_id if oid in res2.assignments else None
            assert d.status == next_status(prev.status, prev.opportunity_id, new_opp)
        if oid in inp2.frozen:
            assert d.reason.code == "FROZEN", (oid, d)
        # A reason is checked against the plan that issued it (spec 7.8): a carried-over reason
        # against solve 1, a new one (including a FROZEN replacement) against solve 2.
        carried = oid in dec1 and d.reason == dec1[oid].reason
        assert d.changed is False or not carried
        if carried:
            assert check_reason(d, inp1, res1, diags1) == [], (oid, d)
        else:
            assert check_reason(d, inp2, res2, diags2) == [], (oid, d)


def test_fleet_covers_strategy_sats():
    # The property test's fleet must cover every satellite the strategies can draw.
    for sat in SATS:
        assert FLEET.by_id(sat).sat_id == sat
