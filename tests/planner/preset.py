"""The preset scenario on the fixture fleet, built once per test process.

The preset is anchored at a fixed date near the fixture snapshot epoch, so tests do not depend on
the day they run. One coarse ephemeris covers the whole preset span; every access computation,
solve and revolution key in these tests comes from it.
"""

from __future__ import annotations

import math
from dataclasses import replace
from datetime import UTC, datetime
from functools import lru_cache

import numpy as np

from planner import access, geometry, orbits, scenario
from planner.model import (
    AccessDiagnostics,
    Ephemeris,
    Fleet,
    Opportunity,
    OrderSpec,
    OrderState,
    Target,
)
from planner.params import COARSE_STEP_S, FROZEN_WINDOW_S, PRESET_SPAN_H

ANCHOR_S = datetime(2026, 12, 4, tzinfo=UTC).timestamp()
SPAN_END_S = ANCHOR_S + PRESET_SPAN_H * 3600.0


@lru_cache(maxsize=1)
def fleet() -> Fleet:
    return orbits.load_fixture_fleet()


@lru_cache(maxsize=1)
def ephemeris() -> Ephemeris:
    return orbits.propagate(fleet(), ANCHOR_S, SPAN_END_S, COARSE_STEP_S)


@lru_cache(maxsize=1)
def preset() -> tuple[list[OrderSpec], dict[str, list[Opportunity]], dict[str, AccessDiagnostics]]:
    """Preset orders and their opportunities over the whole span (shared, like the cron's)."""
    orders = scenario.preset_orders(ANCHOR_S)
    opps, diags = access.access_for_orders(orders, fleet(), ephemeris(), (ANCHOR_S, SPAN_END_S))
    return orders, opps, diags


def sandbox(now_s: float) -> tuple[list[OrderSpec], dict[str, OrderState]]:
    """A new sandbox at now (spec 7.10): preset orders whose window ends after now + 60 min,
    clipped to start at now, all SUBMITTED. Opportunities stay shared with the preset."""
    orders, _opps, _diags = preset()
    picked = [
        replace(o, window_start_s=max(o.window_start_s, now_s))
        for o in orders
        if o.window_end_s > now_s + FROZEN_WINDOW_S
    ]
    return picked, {o.id: OrderState(o.id, "SUBMITTED", None, None) for o in picked}


def subsatellite(ecef_km: np.ndarray) -> Target:
    x, y, z = (float(v) for v in ecef_km)
    lat = math.degrees(math.atan2(z, (1.0 - geometry.WGS84_E2) * math.hypot(x, y)))
    return Target(lat, math.degrees(math.atan2(y, x)))


def night_overhead(after_s: float) -> tuple[Target, float]:
    """A target right under a satellite, at a time after after_s when the sun there is well
    below the horizon, so a pass exists but no collection slot is sunlit."""
    eph = ephemeris()
    start = int(np.searchsorted(eph.times_s, after_s))
    for s in range(eph.ecef_km.shape[0]):
        for i in range(start, len(eph.times_s) - 200, 7):
            tgt = subsatellite(eph.ecef_km[s, i])
            t = float(eph.times_s[i])
            if abs(tgt.lat_deg) > 60.0:
                continue
            sun = geometry.sun_elevation_deg(tgt.lat_deg, tgt.lon_deg, np.array([t]))
            if float(sun[0]) < -25.0:
                return tgt, t
    raise AssertionError("no night pass found")
