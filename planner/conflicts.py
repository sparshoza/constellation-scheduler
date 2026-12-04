"""Conflict model: one collection at a time, a setup gap, and a per-revolution cap."""

from __future__ import annotations

from bisect import bisect_left, bisect_right

from planner.geometry import required_gap_s
from planner.model import Opportunity, SolveInput, SolveResult
from planner.params import (
    COLLECTION_S,
    MAX_PER_REV,
    SETTLE_S,
    SLEW_RATE_DEG_S,
)

# Largest possible start-to-start distance of a conflict: a collection, plus settle, plus the
# slew for the widest possible angle between two lines of sight.
MAX_CONFLICT_SPAN_S = COLLECTION_S + SETTLE_S + 180.0 / SLEW_RATE_DEG_S


def in_conflict(a: Opportunity, b: Opportunity) -> bool:
    """True when two opportunities on one satellite cannot both be flown."""
    if a.sat_id != b.sat_id:
        return False
    earlier, later = (a, b) if (a.start_s, a.id) <= (b.start_s, b.id) else (b, a)
    return later.start_s < earlier.end_s + required_gap_s(earlier.los, later.los)


def conflict_pairs(opps: list[Opportunity]) -> list[tuple[int, int]]:
    """Index pairs (i < j) into opps of every conflicting pair, found by a per-satellite sweep."""
    by_sat: dict[str, list[int]] = {}
    for idx, opp in enumerate(opps):
        by_sat.setdefault(opp.sat_id, []).append(idx)
    pairs: list[tuple[int, int]] = []
    for indices in by_sat.values():
        indices.sort(key=lambda k: (opps[k].start_s, k))
        for pos, i in enumerate(indices):
            for j in indices[pos + 1 :]:
                if opps[j].start_s - opps[i].start_s > MAX_CONFLICT_SPAN_S:
                    break
                if in_conflict(opps[i], opps[j]):
                    pairs.append((min(i, j), max(i, j)))
    return pairs


def pair_candidates(opps: list[Opportunity]) -> int:
    """How many pairs conflict_pairs would test: same satellite, starts within
    MAX_CONFLICT_SPAN_S. An upper bound on the conflict pairs, counted in O(n log n)."""
    by_sat: dict[str, list[float]] = {}
    for opp in opps:
        by_sat.setdefault(opp.sat_id, []).append(opp.start_s)
    total = 0
    for starts in by_sat.values():
        starts.sort()
        for i, s in enumerate(starts):
            total += bisect_right(starts, s + MAX_CONFLICT_SPAN_S) - i - 1
    return total


class Placement:
    """Opportunities placed so far, with conflict and revolution-capacity checks."""

    def __init__(self) -> None:
        self._starts: dict[str, list[float]] = {}
        self._placed: dict[str, list[Opportunity]] = {}
        self._rev_orders: dict[tuple[str, int], list[str]] = {}

    def rev_full(self, sat_id: str, rev: int) -> bool:
        return len(self._rev_orders.get((sat_id, rev), ())) >= MAX_PER_REV

    def _conflicting(self, o: Opportunity) -> list[Opportunity]:
        starts = self._starts.get(o.sat_id)
        if not starts:
            return []
        placed = self._placed[o.sat_id]
        lo = bisect_left(starts, o.start_s - MAX_CONFLICT_SPAN_S)
        hi = bisect_right(starts, o.start_s + MAX_CONFLICT_SPAN_S)
        return [p for p in placed[lo:hi] if in_conflict(p, o)]

    def can_place(self, o: Opportunity) -> bool:
        return not self.rev_full(o.sat_id, o.rev) and not self._conflicting(o)

    def place(self, o: Opportunity) -> None:
        starts = self._starts.setdefault(o.sat_id, [])
        placed = self._placed.setdefault(o.sat_id, [])
        pos = bisect_right(starts, o.start_s)
        starts.insert(pos, o.start_s)
        placed.insert(pos, o)
        self._rev_orders.setdefault((o.sat_id, o.rev), []).append(o.order_id)

    def blockers(self, o: Opportunity) -> list[str]:
        """Order ids standing in the way: conflicting placements, then a full revolution's."""
        seen: dict[str, None] = {}
        for p in self._conflicting(o):
            seen.setdefault(p.order_id)
        if self.rev_full(o.sat_id, o.rev):
            for order_id in self._rev_orders[(o.sat_id, o.rev)]:
                seen.setdefault(order_id)
        return list(seen)


def validate(result: SolveResult, inp: SolveInput) -> list[str]:
    """Human-readable problems with a result; empty when it is feasible."""
    problems: list[str] = []
    known = {o.id: o for opps in inp.opportunities.values() for o in opps}
    orders = {o.id: o for o in inp.orders}
    chosen: list[Opportunity] = []
    for order_id, a in result.assignments.items():
        if order_id not in orders:
            problems.append(f"{order_id}: assigned but not an order in the input")
            continue
        if a.order_id != order_id:
            problems.append(f"{order_id}: assignment names order {a.order_id}")
        opp = known.get(a.opportunity_id)
        if opp is None:
            problems.append(f"{order_id}: opportunity {a.opportunity_id} does not exist")
            continue
        if opp.order_id != order_id:
            problems.append(f"{order_id}: opportunity {opp.id} belongs to order {opp.order_id}")
            continue
        if (a.sat_id, a.start_s, a.end_s) != (opp.sat_id, opp.start_s, opp.end_s):
            problems.append(f"{order_id}: assignment does not match opportunity {opp.id}")
        chosen.append(opp)
    for i, j in conflict_pairs(chosen):
        problems.append(
            f"conflict on {chosen[i].sat_id}: {chosen[i].order_id} and {chosen[j].order_id}"
        )
    per_rev: dict[tuple[str, int], int] = {}
    for opp in chosen:
        key = (opp.sat_id, opp.rev)
        per_rev[key] = per_rev.get(key, 0) + 1
    for (sat_id, rev), count in per_rev.items():
        if count > MAX_PER_REV:
            problems.append(f"{sat_id} revolution {rev}: {count} collections, cap {MAX_PER_REV}")
    for order_id in inp.frozen:
        prev = inp.previous.get(order_id)
        a = result.assignments.get(order_id)
        if a is None or a.opportunity_id != prev:
            problems.append(f"{order_id}: frozen assignment {prev} was not kept")
    value = sum(orders[oid].value for oid in result.assignments if oid in orders)
    if value != result.value:
        problems.append(f"value is {result.value} but assigned orders sum to {value}")
    return problems


__all__ = [
    "MAX_CONFLICT_SPAN_S",
    "Placement",
    "conflict_pairs",
    "in_conflict",
    "validate",
]
