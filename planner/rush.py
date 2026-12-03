"""Rush order: a priority-5 order aimed where the current plan is busiest (spec 7.10).

Picked at click time from the sandbox's plan, so it lands on real contention. Region ranking:
scheduled collections starting in [now, now + RUSH_LOOKAHEAD_H] whose order's target lies
within the region's radius (great-circle) of its centre. Windows: 2-hour spans around the
densest clusters of a region's collections, using only collections that start at or after
now + FROZEN_WINDOW_S + RUSH_FREEZE_MARGIN_S (frozen work cannot be displaced, and the margin
keeps it unfrozen until the real run) and end inside the lookahead. A window
is centred on its cluster and clipped to that range.

Tier one: up to 6 candidates (top 3 regions, each with its densest and second-densest
cluster, the second never overlapping the first). Tier two: one candidate per eligible
scheduled collection (that order's target, a window of RUSH_TARGETED_PAD_S on each side of the
collection). Every candidate first gets a cheap check against the current plan: one with a free
opportunity would simply take it, one with no opportunity would be rejected, and only one whose
every opportunity is taken is confirmed with a dry run (at most 6 per tier, so at most 12 solves
per call). The first YES_WITH_MOVES wins. Otherwise the first candidate with a free slot (tier
one first, taken from the cheap check without a solve), else the top candidate unconfirmed
(logged). Priority 5 is worth 20 scaled points against a move penalty of 1,
so a candidate that needs a taken slot displaces work by construction.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Callable, Iterable, Mapping
from typing import Literal

from planner import access, dryrun, pipeline
from planner.conflicts import Placement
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
    DEFAULT_MAX_OFF_NADIR_DEG,
    FROZEN_WINDOW_S,
    RUSH_CONFIRM_TIME_LIMIT_S,
    RUSH_FREEZE_MARGIN_S,
    RUSH_LOOKAHEAD_H,
    RUSH_TARGETED_PAD_S,
)
from planner.scenario import EARTH_RADIUS_KM, REGIONS, Region

log = logging.getLogger(__name__)

CLUSTER_S = 2 * 3600.0
RUSH_PRIORITY = 5
TOP_REGIONS = 3
REGION_CONFIRMS = 6
TARGETED_CANDIDATES = 6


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


def next_order_id(ids: Iterable[str], prefix: str = "RUSH-", width: int = 0) -> str:
    """<prefix><n> with n one above the highest number already used after prefix, so ids are
    never reused. n is zero-padded to width digits."""
    k = len(prefix)
    numbers = [int(i[k:]) for i in ids if i.startswith(prefix) and i[k:].isdigit()]
    return f"{prefix}{str(max(numbers, default=0) + 1).zfill(width)}"


def _next_id(orders: Iterable[OrderSpec]) -> str:
    """RUSH-<n> with n one above the highest existing rush number, so ids are never reused."""
    return next_order_id(o.id for o in orders)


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
    horizon_end_s: float | None = None,
) -> OrderSpec:
    """The rush order for a sandbox at now, confirmed by dry runs where possible.

    assignments is the current plan (a mapping by order id or an iterable). Only collections of
    orders that are SCHEDULED or MOVED in states count. horizon_end_s is the plan horizon end
    (default as pipeline.plan), passed to the cheap check and the dry runs. Windows start no
    earlier than now + FROZEN_WINDOW_S + RUSH_FREEZE_MARGIN_S, so the work a rush order displaces
    is still unfrozen when the real run happens a little later. Pure: nothing is persisted.
    """
    end = pipeline.default_horizon_end(now_s) if horizon_end_s is None else horizon_end_s
    items = list(assignments.values() if isinstance(assignments, Mapping) else assignments)
    by_id = {o.id: o for o in orders}
    horizon_end = now_s + RUSH_LOOKAHEAD_H * 3600.0
    lo = now_s + FROZEN_WINDOW_S + RUSH_FREEZE_MARGIN_S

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
    targeted = _targeted(items, states, by_id, ranked, order_id, lo, horizon_end)
    if not candidates and not targeted:
        log.warning("rush order: no scheduled collections to aim at; using %s", ranked[0].name)
        return make(ranked[0], lo, lo + CLUSTER_S)

    classify = _classifier(items, states, opps, fleet, eph, now_s, end)

    def confirm(cand: OrderSpec) -> str:
        return dryrun.can_we_take(
            cand,
            orders,
            states,
            opps,
            diags,
            fleet,
            eph,
            now_s,
            horizon_end_s=end,
            time_limit_s=RUSH_CONFIRM_TIME_LIMIT_S,
        ).verdict

    first_free: OrderSpec | None = None
    for tier, cap in ((candidates, REGION_CONFIRMS), (targeted, TARGETED_CANDIDATES)):
        confirmed = 0
        for cand in tier:
            kind = classify(cand)
            if kind == "FREE":
                first_free = first_free or cand
                continue
            if kind == "NONE":
                continue
            if confirmed >= cap:
                break
            confirmed += 1
            verdict = confirm(cand)
            if verdict == "YES_WITH_MOVES":
                return cand
            if verdict == "YES":
                first_free = first_free or cand

    if first_free is not None:
        log.warning("rush order: no candidate displaces work; taking a free slot")
        return first_free
    log.warning("rush order: no candidate confirmed; using the top one unconfirmed")
    return (candidates or targeted)[0]


Kind = Literal["BLOCKED", "FREE", "NONE"]


def _classifier(
    items: list[Assignment],
    states: dict[str, OrderState],
    opps: dict[str, list[Opportunity]],
    fleet: Fleet,
    eph: Ephemeris,
    now_s: float,
    horizon_end_s: float,
) -> Callable[[OrderSpec], Kind]:
    """A cheap check of a candidate against the current plan, without a solve.

    FREE: one of its opportunities can be placed as the plan stands, so a dry run would answer
    YES. NONE: it has no opportunity (a dry run would answer NO). BLOCKED: every opportunity is
    taken, so only a dry run can tell whether displacing work pays. Opportunities are computed as
    the dry run does (order_access on eph over [now, horizon end]); the Placement holds the
    current plan's collections of SCHEDULED or MOVED orders.
    """
    known = {o.id: o for items_ in opps.values() for o in items_}
    placement = Placement()
    for a in items:
        state = states.get(a.order_id)
        p = known.get(a.opportunity_id)
        if p is not None and state is not None and state.status in ("SCHEDULED", "MOVED"):
            placement.place(p)
    horizon = (now_s, horizon_end_s)

    def classify(cand: OrderSpec) -> Kind:
        c_opps, _diag = access.order_access(cand, fleet, eph, horizon)
        live = [o for o in c_opps if o.start_s >= now_s and o.end_s <= horizon[1]]
        if not live:
            return "NONE"
        return "FREE" if any(placement.can_place(o) for o in live) else "BLOCKED"

    return classify


def _targeted(
    items: Iterable[Assignment],
    states: dict[str, OrderState],
    by_id: dict[str, OrderSpec],
    ranked: list[Region],
    order_id: str,
    lo: float,
    hi: float,
) -> list[OrderSpec]:
    """Second tier: aim at one scheduled collection, at its order's target, with a window of
    RUSH_TARGETED_PAD_S on each side of it (clipped to [lo, hi]).

    Eligible: collections of SCHEDULED or MOVED orders below priority 5, not frozen (start at or
    after lo), whole collection inside [lo, hi], off-nadir within the rush order's limit. Ranked
    by region (busiest first, open area last), then lowest order value, earliest start, order id.
    Every eligible collection is returned; the caller checks them cheaply and confirms at most
    TARGETED_CANDIDATES.
    """
    rank = {r.name: k for k, r in enumerate(ranked)}
    pool = []
    for a in items:
        order = by_id.get(a.order_id)
        state = states.get(a.order_id)
        if order is None or state is None or state.status not in ("SCHEDULED", "MOVED"):
            continue
        if order.priority >= RUSH_PRIORITY or a.off_nadir_deg > DEFAULT_MAX_OFF_NADIR_DEG:
            continue
        if a.start_s < lo or a.start_s + COLLECTION_S > hi:
            continue
        region = region_of(order.target, tuple(ranked))
        key = (
            rank[region.name] if region is not None else len(ranked),
            order.value,
            a.start_s,
            order.id,
        )
        pool.append((key, a, order, region))
    pool.sort(key=lambda item: item[0])
    out = []
    for _key, a, order, region in pool:
        where = region.name if region is not None else "open area"
        out.append(
            OrderSpec(
                id=order_id,
                name=f"Rush order, {where}",
                target=order.target,
                window_start_s=max(a.start_s - RUSH_TARGETED_PAD_S, lo),
                window_end_s=min(a.end_s + RUSH_TARGETED_PAD_S, hi),
                priority=RUSH_PRIORITY,
            )
        )
    return out


__all__ = ["cluster_windows", "next_order_id", "pick_rush_order", "region_of"]
