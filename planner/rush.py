"""Rush order: a priority-5 order aimed where the current plan is busiest (spec 7.10).

Picked at click time from the sandbox's plan, so it lands on real contention. Region ranking:
scheduled collections starting in [now, now + RUSH_LOOKAHEAD_H] whose order's target lies
within the region's radius (great-circle) of its centre. Windows: 2-hour spans around the
densest clusters of a region's collections, using only collections that start at or after
now + FROZEN_WINDOW_S (frozen work cannot be displaced) and end inside the lookahead. A window
is centred on its cluster and clipped to that range.

Up to 6 candidates (top 3 regions, each with its densest and second-densest cluster, the
second never overlapping the first) are confirmed with a dry run, and the first whose verdict
is YES_WITH_MOVES wins; then the first YES; then the top candidate unconfirmed (logged).
Priority 5 is worth 20 scaled points against a move penalty of 1, so a candidate that needs a
taken slot displaces work by construction.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Iterable, Mapping

from planner import dryrun
from planner.model import (
    AccessDiagnostics,
    Assignment,
    Ephemeris,
    Fleet,
    Opportunity,
    OrderSpec,
    OrderState,
    Target,
)
from planner.params import (
    COLLECTION_S,
    FROZEN_WINDOW_S,
    RUSH_CONFIRM_TIME_LIMIT_S,
    RUSH_LOOKAHEAD_H,
)
from planner.scenario import EARTH_RADIUS_KM, REGIONS, Region

log = logging.getLogger(__name__)

CLUSTER_S = 2 * 3600.0
RUSH_PRIORITY = 5
TOP_REGIONS = 3


def _distance_km(a: Target, lat_deg: float, lon_deg: float) -> float:
    p1, p2 = math.radians(a.lat_deg), math.radians(lat_deg)
    dp, dl = p2 - p1, math.radians(lon_deg - a.lon_deg)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(min(1.0, math.sqrt(h)))


def region_of(target: Target, regions: tuple[Region, ...] = REGIONS) -> Region | None:
    """The first region whose centre is within its radius of the target, else None."""
    for r in regions:
        if _distance_km(target, r.lat_deg, r.lon_deg) <= r.radius_km:
            return r
    return None


def _densest(starts: list[float], lo: float, hi: float) -> tuple[int, float, float] | None:
    """(count, window start, window end) of the 2-hour span holding the most collections that
    fit in [lo, hi]; ties go to the earliest. The window is centred on the cluster and clipped
    to [lo, hi], which never cuts a collection of the cluster."""
    pts = sorted(t for t in starts if lo <= t and t + COLLECTION_S <= hi)
    if not pts:
        return None
    reach = CLUSTER_S - COLLECTION_S
    best_i, best_j, j = 0, 0, 0
    for i, p in enumerate(pts):
        j = max(j, i)
        while j + 1 < len(pts) and pts[j + 1] <= p + reach:
            j += 1
        if j - i > best_j - best_i:
            best_i, best_j = i, j
    mid = (pts[best_i] + pts[best_j] + COLLECTION_S) / 2.0
    w0 = max(mid - CLUSTER_S / 2.0, lo)
    w1 = min(mid + CLUSTER_S / 2.0, hi)
    return best_j - best_i + 1, w0, w1


def cluster_windows(starts: list[float], lo: float, hi: float) -> list[tuple[float, float]]:
    """The densest 2-hour window and the second-densest one that does not overlap it."""
    first = _densest(starts, lo, hi)
    if first is None:
        return []
    _n, w0, w1 = first
    sides = [_densest(starts, lo, w0), _densest(starts, w1, hi)]
    rest = [s for s in sides if s is not None]
    if not rest:
        return [(w0, w1)]
    _m, v0, v1 = max(rest, key=lambda s: (s[0], -s[1]))
    return [(w0, w1), (v0, v1)]


def _next_id(orders: Iterable[OrderSpec]) -> str:
    return f"RUSH-{1 + sum(1 for o in orders if o.id.startswith('RUSH-'))}"


def pick_rush_order(
    states: dict[str, OrderState],
    opps: dict[str, list[Opportunity]],
    assignments: Mapping[str, Assignment] | Iterable[Assignment],
    fleet: Fleet,
    eph: Ephemeris,
    now_s: float,
    regions: tuple[Region, ...] = REGIONS,
    *,
    orders: list[OrderSpec],
    diags: dict[str, AccessDiagnostics],
) -> OrderSpec:
    """The rush order for a sandbox at now, confirmed by dry runs where possible.

    assignments is the current plan (a mapping by order id or an iterable). Only collections of
    orders that are SCHEDULED or MOVED in states count. Pure: nothing is persisted.
    """
    items = assignments.values() if isinstance(assignments, Mapping) else assignments
    by_id = {o.id: o for o in orders}
    horizon_end = now_s + RUSH_LOOKAHEAD_H * 3600.0
    lo = now_s + FROZEN_WINDOW_S

    counts = {r.name: 0 for r in regions}
    starts: dict[str, list[float]] = {r.name: [] for r in regions}
    for a in items:
        state = states.get(a.order_id)
        order = by_id.get(a.order_id)
        if order is None or state is None or state.status not in ("SCHEDULED", "MOVED"):
            continue
        if not now_s <= a.start_s <= horizon_end:
            continue
        region = region_of(order.target, regions)
        if region is not None:
            counts[region.name] += 1
            starts[region.name].append(a.start_s)

    ranked = sorted(regions, key=lambda r: -counts[r.name])  # stable: ties keep region order
    order_id = _next_id(orders)

    def make(region: Region, w0: float, w1: float) -> OrderSpec:
        return OrderSpec(
            id=order_id,
            name=f"Rush order, {region.name}",
            target=Target(region.lat_deg, region.lon_deg),
            window_start_s=w0,
            window_end_s=w1,
            priority=RUSH_PRIORITY,
        )

    candidates = [
        make(r, w0, w1)
        for r in ranked[:TOP_REGIONS]
        if counts[r.name] > 0
        for w0, w1 in cluster_windows(starts[r.name], lo, horizon_end)
    ]
    if not candidates:
        log.warning("rush order: no scheduled collections to aim at; using %s", ranked[0].name)
        return make(ranked[0], lo, lo + CLUSTER_S)

    first_yes: OrderSpec | None = None
    for cand in candidates:
        answer = dryrun.can_we_take(
            cand,
            orders,
            states,
            opps,
            diags,
            fleet,
            eph,
            now_s,
            time_limit_s=RUSH_CONFIRM_TIME_LIMIT_S,
        )
        if answer.verdict == "YES_WITH_MOVES":
            return cand
        if answer.verdict == "YES" and first_yes is None:
            first_yes = cand
    if first_yes is not None:
        log.warning("rush order: no candidate displaces work; taking a free slot")
        return first_yes
    log.warning("rush order: no candidate confirmed; using the top one unconfirmed")
    return candidates[0]


__all__ = ["cluster_windows", "pick_rush_order", "region_of"]
