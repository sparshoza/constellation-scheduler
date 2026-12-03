"""Access windows and imaging opportunities for point targets.

For one order: clip its window to the horizon and to the ephemeris, find coarse runs where
the off-nadir angle is near the limit, refine each run at 1 s on that satellite alone, and
cut each pass into a few candidate collection slots.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace

import numpy as np
from sgp4.api import Satrec

from planner import geometry, orbits
from planner.model import (
    AccessDiagnostics,
    Ephemeris,
    Fleet,
    Opportunity,
    OrderSpec,
    PassRecord,
)
from planner.params import (
    CANDIDATE_SPACING_S,
    COLLECTION_S,
    MAX_CANDIDATES_PER_PASS,
    MIN_SUN_ELEVATION_DEG,
    REFINE_STEP_S,
)

COARSE_MARGIN_DEG = 3.0
# Bounds the off-nadir change over half a coarse step (15 s, about 110 km along track) for
# the lowest orbits in the fleet (about 450 km), with room to spare.
MINIMUM_SEED_DEG = 20.0


def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
    """Inclusive (first, last) index pairs of each contiguous True stretch."""
    padded = np.concatenate([[False], mask, [False]]).astype(np.int8)
    edges = np.flatnonzero(np.diff(padded))
    return [(int(a), int(b) - 1) for a, b in zip(edges[::2], edges[1::2], strict=True)]


def _candidate_indices(first: int, last: int, i_min: int) -> tuple[int, list[int]]:
    """All collection starts of a pass as refine-grid indices, and the minimum point.

    Starts lie every CANDIDATE_SPACING_S from the pass start while the 15 s collection still
    ends inside the pass. The minimum off-nadir time is always a candidate (moved earlier if
    the collection would overrun the pass end); grid starts closer than the spacing to it are
    dropped. An empty list means the pass cannot hold a collection.
    """
    step = int(round(CANDIDATE_SPACING_S / REFINE_STEP_S))
    collect = int(round(COLLECTION_S / REFINE_STEP_S))
    last_start = last - collect
    if last_start < first:
        return -1, []
    best = min(i_min, last_start)
    grid = [i for i in range(first, last_start + 1, step) if abs(i - best) >= step]
    return best, sorted([best, *grid])


def _cap(indices: list[int], best: int) -> list[int]:
    """Keep the minimum point and the starts nearest to it, which stay evenly spaced."""
    ranked = sorted(indices, key=lambda i: (abs(i - best), i))
    return sorted(ranked[:MAX_CANDIDATES_PER_PASS])


def order_access(
    order: OrderSpec, fleet: Fleet, eph: Ephemeris, horizon: tuple[float, float]
) -> tuple[list[Opportunity], AccessDiagnostics]:
    """Opportunities and pass records for one order.

    A pass is a contiguous stretch of 1 s samples within the off-nadir limit. It is recorded
    only if it can hold a collection (at least one candidate start). Candidates with the sun
    at least MIN_SUN_ELEVATION_DEG above the target at their start become opportunities (at
    most MAX_CANDIDATES_PER_PASS per pass); a pass is daylight iff it has at least one.
    rev comes from the coarse ephemeris sample at or before each start.
    """
    if eph.ecef_km.shape[0] != len(fleet.sats):
        raise ValueError(
            f"ephemeris has {eph.ecef_km.shape[0]} satellites, fleet has {len(fleet.sats)}"
        )
    times = eph.times_s
    t0 = max(order.window_start_s, horizon[0], float(times[0]))
    t1 = min(order.window_end_s, horizon[1], float(times[-1]))
    if t1 <= t0:
        return [], AccessDiagnostics(passes=())

    # Coarse samples bracketing [t0, t1]: one before the start and one after the end.
    lo = max(int(np.searchsorted(times, t0, side="right")) - 1, 0)
    hi = min(int(np.searchsorted(times, t1, side="left")), len(times) - 1)
    coarse_t = times[lo : hi + 1]
    pad = float(times[1] - times[0]) if len(times) > 1 else REFINE_STEP_S
    target = geometry.geodetic_to_ecef(order.target.lat_deg, order.target.lon_deg)
    limit = order.max_off_nadir_deg
    coarse_off = geometry.off_nadir_deg(eph.ecef_km[:, lo : hi + 1], target)
    # Near the nadir the angle changes fast between 30 s samples, so a short pass can fall
    # between two samples that are both well outside limit + margin. Coarse local minima
    # within the wider seed bound are refined as well, so no pass is missed.
    padded = np.pad(coarse_off, ((0, 0), (1, 1)), constant_values=np.inf)
    local_min = (coarse_off <= padded[:, :-2]) & (coarse_off <= padded[:, 2:])
    near = (coarse_off <= limit + COARSE_MARGIN_DEG) | (
        local_min & (coarse_off <= limit + MINIMUM_SEED_DEG)
    )

    opps: list[Opportunity] = []
    passes: list[PassRecord] = []
    seen: set[str] = set()
    for s_idx in np.flatnonzero(near.any(axis=1)):
        sat = fleet.sats[int(s_idx)]
        rec: Satrec = orbits.satrec(sat)
        spans: list[list[float]] = []
        for a, b in _runs(near[s_idx]):
            ra = max(t0, float(coarse_t[a]) - pad)
            rb = min(t1, float(coarse_t[b]) + pad)
            if spans and ra <= spans[-1][1]:
                spans[-1][1] = max(spans[-1][1], rb)
            elif ra <= rb:
                spans.append([ra, rb])
        for ra, rb in spans:
            # Never past rb: rb is clipped to the window, horizon and ephemeris end.
            count = int(np.floor((rb - ra) / REFINE_STEP_S + 1e-9)) + 1
            grid_t = ra + REFINE_STEP_S * np.arange(count)
            ecef = orbits.propagate_one(sat, grid_t, rec)
            off = geometry.off_nadir_deg(ecef, target)
            for first, last in _runs(off <= limit):
                i_min = first + int(np.argmin(off[first : last + 1]))
                best, cands = _candidate_indices(first, last, i_min)
                if not cands:
                    continue  # too short to hold a collection: not counted as access
                sun = geometry.sun_elevation_deg(
                    order.target.lat_deg, order.target.lon_deg, grid_t[cands]
                )
                lit = [i for i, el in zip(cands, sun, strict=True) if el >= MIN_SUN_ELEVATION_DEG]
                picks = _cap(lit, best) if lit else []
                emitted: list[float] = []
                if picks:
                    los = geometry.line_of_sight(ecef[picks], target)
                    rev_idx = np.searchsorted(times, grid_t[picks], side="right") - 1
                for k, i in enumerate(picks):
                    start = float(grid_t[i])
                    opp_id = f"{order.id}:{sat.sat_id}:{int(start)}"
                    if opp_id in seen:
                        continue
                    seen.add(opp_id)
                    emitted.append(start)
                    opps.append(
                        Opportunity(
                            id=opp_id,
                            order_id=order.id,
                            sat_id=sat.sat_id,
                            start_s=start,
                            end_s=start + COLLECTION_S,
                            off_nadir_deg=float(off[i]),
                            los=(float(los[k, 0]), float(los[k, 1]), float(los[k, 2])),
                            rev=int(eph.rev[s_idx, rev_idx[k]]),
                        )
                    )
                passes.append(
                    PassRecord(
                        sat_id=sat.sat_id,
                        start_s=float(grid_t[first]),
                        end_s=float(grid_t[last]),
                        min_off_nadir_deg=float(off[i_min]),
                        candidate_starts=tuple(float(grid_t[i]) for i in cands),
                        daylight_starts=tuple(emitted),
                    )
                )
    opps.sort(key=lambda o: (o.start_s, o.sat_id))
    passes.sort(key=lambda p: (p.start_s, p.sat_id))
    return opps, AccessDiagnostics(passes=tuple(passes))


def access_for_orders(
    orders: Iterable[OrderSpec], fleet: Fleet, eph: Ephemeris, horizon: tuple[float, float]
) -> tuple[dict[str, list[Opportunity]], dict[str, AccessDiagnostics]]:
    opps: dict[str, list[Opportunity]] = {}
    diags: dict[str, AccessDiagnostics] = {}
    for order in orders:
        opps[order.id], diags[order.id] = order_access(order, fleet, eph, horizon)
    return opps, diags


def as_of(
    opps: dict[str, list[Opportunity]],
    diags: dict[str, AccessDiagnostics],
    now_s: float,
    horizon_end_s: float,
    keep: dict[str, str],
) -> tuple[dict[str, list[Opportunity]], dict[str, AccessDiagnostics]]:
    """Window opportunities and pass records to [now_s, horizon_end_s].

    A collection start survives if it is at or after now and its collection ends by the
    horizon end. Opportunities survive the same way, or if their id is the retained one for
    their order in keep (frozen and past assignments). Each pass keeps only its surviving
    candidate and daylight starts (the kept opportunity counts as surviving), and a pass
    with no surviving candidate is dropped. So after windowing an order still has
    opportunities iff it has a daylight pass. This is the only time filter: every solve,
    dry run and reason goes through it. Inputs are not modified.
    """

    def live(start: float) -> bool:
        return start >= now_s and start + COLLECTION_S <= horizon_end_s

    out_opps: dict[str, list[Opportunity]] = {}
    held: dict[str, tuple[str, float]] = {}
    for order_id, items in opps.items():
        kept_id = keep.get(order_id)
        out_opps[order_id] = []
        for o in items:
            if o.id == kept_id:
                held[order_id] = (o.sat_id, o.start_s)
            if live(o.start_s) or o.id == kept_id:
                out_opps[order_id].append(o)

    out_diags: dict[str, AccessDiagnostics] = {}
    for order_id, d in diags.items():
        out_opps.setdefault(order_id, [])
        kept = held.get(order_id)
        passes = []
        for p in d.passes:
            cands = tuple(t for t in p.candidate_starts if live(t) or kept == (p.sat_id, t))
            if cands:
                lit = tuple(t for t in p.daylight_starts if live(t) or kept == (p.sat_id, t))
                passes.append(replace(p, candidate_starts=cands, daylight_starts=lit))
        out_diags[order_id] = AccessDiagnostics(passes=tuple(passes))
    return out_opps, out_diags
