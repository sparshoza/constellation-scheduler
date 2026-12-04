from __future__ import annotations

import pytest

from planner.explain import decide
from planner.lifecycle import next_status
from planner.model import AccessDiagnostics, OrderState, Reason, SolveInput, SolveResult
from tests.planner._reasons_helpers import FLEET, NOW, at, opp, order, result_of


@pytest.mark.parametrize(
    ("prev", "prev_opp", "new_opp", "expected"),
    [
        ("SUBMITTED", None, "A-0", "SCHEDULED"),
        ("SUBMITTED", None, None, "REJECTED"),
        ("SCHEDULED", "A-0", "A-0", "SCHEDULED"),
        ("SCHEDULED", "A-0", "A-1", "MOVED"),
        ("SCHEDULED", "A-0", None, "REJECTED"),
        ("MOVED", "A-1", "A-1", "MOVED"),
        ("MOVED", "A-1", "A-2", "MOVED"),
        ("MOVED", "A-1", None, "REJECTED"),
    ],
)
def test_next_status_table(prev, prev_opp, new_opp, expected):
    assert next_status(prev, prev_opp, new_opp) == expected


@pytest.mark.parametrize(
    ("prev", "prev_opp", "new_opp", "expected"),
    [
        ("SUBMITTED", None, None, "SUBMITTED"),
        ("SUBMITTED", None, "A-0", "SCHEDULED"),
        ("SCHEDULED", "A-0", None, "REJECTED"),
        ("MOVED", "A-1", None, "REJECTED"),
    ],
)
def test_defer_keeps_only_unassigned_submitted_orders_waiting(prev, prev_opp, new_opp, expected):
    assert next_status(prev, prev_opp, new_opp, defer=True) == expected


def test_rejected_is_final():
    with pytest.raises(ValueError):
        next_status("REJECTED", None, "A-0")
    with pytest.raises(ValueError):
        next_status("REJECTED", None, None)

    # decide passes a REJECTED order through untouched, even when a slot would now be free.
    old = Reason("REJECTED_DARK", {"geometric_passes": 1, "daylight_passes": 0}, "old text")
    a0 = opp("A", at(14, 2))
    inp = SolveInput([order("A")], {"A": [a0]}, {}, set(), NOW)
    states = {"A": OrderState("A", "REJECTED", None, old)}
    res: SolveResult = result_of(inp, [])
    out = decide(inp, states, res, {"A": AccessDiagnostics(())}, FLEET)
    d = out["A"]
    assert d.status == "REJECTED"
    assert d.opportunity_id is None
    assert d.reason is old
    assert d.changed is False


def test_moved_persists():
    # A MOVED order that stays on the same opportunity stays MOVED and keeps its old reason.
    a1 = opp("A", at(16, 40), sat="SAT-02", k=1)
    inp = SolveInput([order("A")], {"A": [a1]}, {"A": a1.id}, set(), NOW)
    old = Reason("MOVED_PLAN", {"x": 1}, "Moved to SAT-02 at 16:40 UTC to fit more orders overall.")
    states = {"A": OrderState("A", "MOVED", a1.id, old)}
    out = decide(inp, states, result_of(inp, [a1]), {}, FLEET)
    d = out["A"]
    assert d.status == "MOVED"
    assert d.opportunity_id == a1.id
    assert d.reason is old
    assert d.changed is False
