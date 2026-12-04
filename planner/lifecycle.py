"""Order lifecycle: how a status changes after a CP-SAT run. REJECTED is final."""

from __future__ import annotations

from planner.model import Status


def next_status(
    prev: Status, prev_opp: str | None, new_opp: str | None, defer: bool = False
) -> Status:
    """The status after a solve, given the previous slot and the new one (None if unassigned).

    defer keeps an unassigned SUBMITTED order SUBMITTED instead of rejecting it; the caller sets
    it when the order's window runs past the plan horizon and DEFER_ORDERS_PAST_HORIZON is on.
    """
    if prev == "REJECTED":
        raise ValueError("a rejected order is final and is not re-planned")
    if prev == "SUBMITTED":
        if new_opp is not None:
            return "SCHEDULED"
        return "SUBMITTED" if defer else "REJECTED"
    if new_opp is None:
        return "REJECTED"
    return prev if new_opp == prev_opp else "MOVED"


__all__ = ["next_status"]
