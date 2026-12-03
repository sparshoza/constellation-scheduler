from __future__ import annotations

import numpy as np
import pytest

from planner.capacity import CapacityBucket, FleetDay, capacity, fleet_daily
from planner.model import Assignment, Ephemeris, Fleet, FleetSat
from planner.params import COLLECTION_S, MAX_PER_REV
from tests.planner import preset

T0 = 1_796_256_000.0
PERIOD = 6000.0  # 100 min, mean motion 14.4 rev/day


def _eph(first_crossing: list[float], hours: float = 24.0) -> Ephemeris:
    """60 s samples; satellite s crosses the ascending node at first_crossing[s] + k * PERIOD."""
    times = T0 + np.arange(0.0, hours * 3600.0 + 1.0, 60.0)
    rev = np.zeros((len(first_crossing), len(times)), dtype=np.int64)
    for s, c in enumerate(first_crossing):
        rev[s] = np.where(times >= T0 + c, np.floor((times - T0 - c) / PERIOD) + 1, 0)
    zeros = np.zeros((len(first_crossing), len(times), 3))
    return Ephemeris(times_s=times, teme_km=zeros, ecef_km=zeros, rev=rev)


def _fleet(n: int) -> Fleet:
    sats = tuple(
        FleetSat(f"SAT-{k:02d}", 90000 + k, f"TEST {k}", {"MEAN_MOTION": "14.4"})
        for k in range(1, n + 1)
    )
    return Fleet(sats=sats, epoch_s=T0, source="test")


def _a(oid: str, sat: str, start: float) -> Assignment:
    return Assignment(oid, f"{oid}-0", sat, start, start + COLLECTION_S, 10.0)


def test_capacity_percent():
    # SAT-01 crosses at +3000 s, +9000 s, ... The 6 h bucket [0, 21600) overlaps the revolution
    # that started at -3000 s by half, three whole ones, and the one from 21000 s by a tenth:
    # 3.6 revolutions, 21.6 slots, rounded down to 21.
    eph = _eph([3000.0, 0.0])
    assignments = [
        _a("A", "SAT-01", T0 + 100.0),
        _a("B", "SAT-01", T0 + 21599.0),
        _a("C", "SAT-01", T0 + 21600.0),  # next bucket
        _a("D", "SAT-02", T0 + 40000.0),
    ]
    out = capacity(assignments, eph, _fleet(2), T0, T0 + 12 * 3600.0)
    assert [(b.sat_id, b.start_s - T0, b.end_s - T0) for b in out] == [
        ("SAT-01", 0.0, 21600.0),
        ("SAT-01", 21600.0, 43200.0),
        ("SAT-02", 0.0, 21600.0),
        ("SAT-02", 21600.0, 43200.0),
    ]
    assert out[0] == CapacityBucket("SAT-01", T0, T0 + 21600.0, planned=2, limit=21)
    # [21600, 43200): 0.9 of the revolution from 21000, then 27000, 33000, 39000 whole... and
    # 0.7 of the one from 39000 to 45000: 0.9 + 2 + 0.7 = 3.6 -> 21.
    assert (out[1].planned, out[1].limit) == (1, 21)
    # SAT-02 crosses at 0, 6000, ...: [0, 21600) holds 3.6 revolutions as well.
    assert (out[2].planned, out[2].limit) == (0, 21)
    assert (out[3].planned, out[3].limit) == (1, 21)


def test_whole_revolutions_are_not_lost_to_rounding():
    # A 100 min bucket that exactly covers one revolution holds MAX_PER_REV.
    eph = _eph([0.0])
    out = capacity([], eph, _fleet(1), T0 + PERIOD, T0 + 2 * PERIOD, bucket_h=6)
    assert [(b.planned, b.limit) for b in out] == [(0, MAX_PER_REV)]


def test_last_bucket_is_clipped_to_end():
    eph = _eph([0.0])
    out = capacity([], eph, _fleet(1), T0, T0 + 8 * 3600.0, bucket_h=6)
    assert [b.end_s - b.start_s for b in out] == [21600.0, 7200.0]
    # 7200 s of 6000 s revolutions: 1.2 revolutions, 7.2 slots -> 7.
    assert out[1].limit == 7


def test_range_outside_ephemeris_raises():
    eph = _eph([0.0], hours=12.0)
    with pytest.raises(ValueError, match="ephemeris"):
        capacity([], eph, _fleet(1), T0, T0 + 13 * 3600.0)


def test_fixture_fleet_daily_limit_matches_mean_motion():
    fleet = preset.fleet()
    day = preset.ANCHOR_S + 86400.0
    out = capacity([], preset.ephemeris(), fleet, day, day + 86400.0)
    for sat in fleet.sats:
        total = sum(b.limit for b in out if b.sat_id == sat.sat_id)
        revs_per_day = float(sat.omm["MEAN_MOTION"])
        # Four 6 h buckets, each rounded down: at most 4 slots lost to rounding.
        assert MAX_PER_REV * revs_per_day - 4 - 1 <= total <= MAX_PER_REV * revs_per_day + 1


def test_fleet_daily_prorates_the_whole_day_once():
    # Two satellites, 14.4 revolutions each in a day: 28.8 * 6 = 172.8 -> 172. Summing the
    # floored 6 h buckets would give 4 * 21 * 2 = 168.
    eph = _eph([3000.0, 0.0], hours=30.0)
    assignments = [
        _a("A", "SAT-01", T0 + 100.0),
        _a("B", "SAT-02", T0 + 86399.0),
        _a("C", "SAT-02", T0 + 86400.0),
    ]
    days = fleet_daily(assignments, eph, _fleet(2), T0, T0 + 30 * 3600.0)
    assert days[0] == FleetDay(T0, T0 + 86400.0, planned=2, limit=172)
    buckets = capacity(assignments, eph, _fleet(2), T0, T0 + 86400.0)
    assert sum(b.limit for b in buckets) == 168
    # The last day is clipped to end: 6 h, 3.6 revolutions each, 43.2 -> 43.
    assert days[1] == FleetDay(T0 + 86400.0, T0 + 30 * 3600.0, planned=1, limit=43)
