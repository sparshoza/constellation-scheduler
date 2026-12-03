"""Order lifecycle: how a status changes after a CP-SAT run. REJECTED is final."""

from __future__ import annotations

from planner.model import Status


def next_status(prev: Status, prev_opp: str | None, new_opp: str | None) -> Status:
    """The status after a solve, given the previous slot and the new one (None if unassigned)."""
    if prev == "REJECTED":
        raise ValueError("a rejected order is final and is not re-planned")
    if prev == "SUBMITTED":
        return "SCHEDULED" if new_opp is not None else "REJECTED"
    if new_opp is None:
        return "REJECTED"
    return prev if new_opp == prev_opp else "MOVED"


__all__ = ["next_status"]
