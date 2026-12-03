"""Access windows and imaging opportunities for point targets.

For one order: clip its window to the horizon and to the ephemeris, find coarse runs where
the off-nadir angle is near the limit, refine each run at 1 s on that satellite alone, and
cut each pass into a few candidate collection slots.
"""

from __future__ import annotations

from collections.abc import Iterable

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


def _pick_candidates(first: int, last: int, i_min: int, daylit: np.ndarray) -> list[int]:
    """Indices into the refine grid of up to MAX_CANDIDATES_PER_PASS collection starts.

    Starts lie every CANDIDATE_SPACING_S from the pass start while the 15 s collection still
    ends inside the pass. The minimum off-nadir time is always a candidate (moved earlier if
    the collection would overrun the pass end); grid starts closer than the spacing to it are
    dropped. Night starts are removed, then the cap keeps the minimum point and the starts
    nearest to it, which stay evenly spaced.
    """
    step = int(round(CANDIDATE_SPACING_S / REFINE_STEP_S))
    collect = int(round(COLLECTION_S / REFINE_STEP_S))
    last_start = last - collect
    if last_start < first:
        return []
    best = min(i_min, last_start)
    grid = [i for i in range(first, last_start + 1, step) if abs(i - best) >= step]
    picks = [i for i in [best, *grid] if daylit[i]]
    picks.sort(key=lambda i: (abs(i - best), i))
    return sorted(picks[:MAX_CANDIDATES_PER_PASS])


def order_access(
    order: OrderSpec, fleet: Fleet, eph: Ephemeris, horizon: tuple[float, float]
) -> tuple[list[Opportunity], AccessDiagnostics]:
    """Opportunities and pass records for one order.

    A pass is a contiguous stretch of 1 s samples within the off-nadir limit (geometric).
    A pass is daylight when any of its candidate starts has the sun at least
    MIN_SUN_ELEVATION_DEG above the target; a pass too short to hold one collection has no
    candidates and is judged by the sun at its start. Only daylight candidates become
    opportunities. rev comes from the coarse ephemeris sample at or before each start.
    """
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
            grid_t = np.arange(ra, rb + REFINE_STEP_S / 2.0, REFINE_STEP_S)
            ecef = orbits.propagate_one(sat, grid_t, rec)
            off = geometry.off_nadir_deg(ecef, target)
            for first, last in _runs(off <= limit):
                i_min = first + int(np.argmin(off[first : last + 1]))
                sun_up = np.zeros(len(grid_t), dtype=bool)
                sun_up[first : last + 1] = (
                    geometry.sun_elevation_deg(
                        order.target.lat_deg, order.target.lon_deg, grid_t[first : last + 1]
                    )
                    >= MIN_SUN_ELEVATION_DEG
                )
                picks = _pick_candidates(first, last, i_min, sun_up)
                any_cand = _pick_candidates(first, last, i_min, np.ones_like(sun_up))
                daylight = bool(picks) if any_cand else bool(sun_up[first])
                passes.append(
                    PassRecord(
                        sat_id=sat.sat_id,
                        start_s=float(grid_t[first]),
                        end_s=float(grid_t[last]),
                        min_off_nadir_deg=float(off[i_min]),
                        daylight=daylight,
                    )
                )
                if not picks:
                    continue
                los = geometry.line_of_sight(ecef[picks], target)
                rev_idx = np.searchsorted(times, grid_t[picks], side="right") - 1
                for k, i in enumerate(picks):
                    start = float(grid_t[i])
                    opp_id = f"{order.id}:{sat.sat_id}:{int(start)}"
                    if opp_id in seen:
                        continue
                    seen.add(opp_id)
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

    Opportunities stay if they start at or after now and end by the horizon end, or if
    their id is the retained one for their order in keep (frozen and past assignments).
    Pass records stay if they end after now and start before the horizon end. This is the
    only time filter: every solve, dry run and reason goes through it. Inputs are not
    modified.
    """
    out_opps: dict[str, list[Opportunity]] = {}
    for order_id, items in opps.items():
        kept_id = keep.get(order_id)
        out_opps[order_id] = [
            o for o in items if (o.start_s >= now_s and o.end_s <= horizon_end_s) or o.id == kept_id
        ]
    out_diags = {
        order_id: AccessDiagnostics(
            passes=tuple(p for p in d.passes if p.end_s > now_s and p.start_s < horizon_end_s)
        )
        for order_id, d in diags.items()
    }
    return out_opps, out_diags
