from __future__ import annotations

import math
import time

import numpy as np
import pytest
from sgp4 import omm
from sgp4.api import Satrec
from skyfield.api import load, wgs84
from skyfield.sgp4lib import EarthSatellite
from skyfield.toposlib import itrs

from planner import access, geometry, orbits
from planner.model import Fleet, OrderSpec, Target
from planner.params import (
    CANDIDATE_SPACING_S,
    COLLECTION_S,
    MAX_CANDIDATES_PER_PASS,
    MIN_SUN_ELEVATION_DEG,
)

DAY = 86400.0


@pytest.fixture(scope="module")
def fleet():
    return orbits.load_fixture_fleet()


@pytest.fixture(scope="module")
def anchor(fleet):
    """00:00 UTC of the day after the snapshot epoch."""
    return math.floor(fleet.epoch_s / DAY) * DAY + DAY


@pytest.fixture(scope="module")
def one_sat(fleet):
    # SAT-06 crosses the equator mid-morning, so it sees targets in clear daylight and night.
    return Fleet(sats=(fleet.by_id("SAT-06"),), epoch_s=fleet.epoch_s, source=fleet.source)


@pytest.fixture(scope="module")
def eph_one(one_sat, anchor):
    return orbits.propagate(one_sat, anchor, anchor + DAY, 30.0)


@pytest.fixture(scope="module")
def eph_all(fleet, anchor):
    return orbits.propagate(fleet, anchor, anchor + DAY, 30.0)


def _subsat(ecef: np.ndarray) -> Target:
    x, y, z = (float(v) for v in ecef)
    lat = math.degrees(math.atan2(z, (1.0 - geometry.WGS84_E2) * math.hypot(x, y)))
    return Target(lat, math.degrees(math.atan2(y, x)))


def _overhead(eph, sat_idx: int, want_daylight: bool) -> tuple[Target, float]:
    """A target under the satellite at a time when the sun is clearly up (or clearly down)."""
    for i in range(10, len(eph.times_s) - 10):
        tgt = _subsat(eph.ecef_km[sat_idx, i])
        t = eph.times_s[i]
        sun = float(geometry.sun_elevation_deg(tgt.lat_deg, tgt.lon_deg, np.array([t]))[0])
        if (want_daylight and sun > 30.0) or (not want_daylight and sun < -20.0):
            return tgt, float(t)
    raise AssertionError("no suitable sample")


def _order(target, start, end, oid="ORD-1", limit=30.0) -> OrderSpec:
    return OrderSpec(oid, oid, target, start, end, 3, limit)


def _skyfield_times(times_s: np.ndarray):
    ts = load.timescale(builtin=True)
    # Unix time ignores leap seconds, so go through the UTC calendar, not seconds since 1970.
    stamps = times_s.astype("datetime64[s]").astype(object)
    return ts, ts.utc(
        [d.year for d in stamps],
        [d.month for d in stamps],
        [d.day for d in stamps],
        [d.hour for d in stamps],
        [d.minute for d in stamps],
        [d.second + (x % 1.0) for d, x in zip(stamps, times_s, strict=True)],
    )


def _skyfield_off_nadir(fleet_sat, target_ecef, times_s):
    """Off-nadir angle in degrees from skyfield vectors, computed here by hand."""
    rec = Satrec()
    omm.initialize(rec, fleet_sat.omm)
    ts, t = _skyfield_times(times_s)
    sat = EarthSatellite.from_satrec(rec, ts).at(t).frame_xyz(itrs).km.T
    look = target_ecef - sat
    cos = np.sum(-sat * look, axis=1) / (np.linalg.norm(sat, axis=1) * np.linalg.norm(look, axis=1))
    angle = np.degrees(np.arccos(np.clip(cos, -1.0, 1.0)))
    # A target behind the Earth also lies near the nadir: require it above its horizon.
    visible = np.sum(-look * target_ecef, axis=1) > 0.0
    return np.where(visible, angle, np.inf)


def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
    padded = np.concatenate([[False], mask, [False]])
    edges = np.flatnonzero(np.diff(padded.astype(int)))
    return list(zip(edges[::2], edges[1::2] - 1, strict=True))


def test_window_edges_match_skyfield(one_sat, eph_one, anchor):
    target = Target(40.0, -100.0)
    start, end = anchor, anchor + DAY
    _opps, diag = access.order_access(_order(target, start, end), one_sat, eph_one, (start, end))

    # Reference: skyfield positions at 10 s to find passes, then 1 s around each edge.
    tgt = wgs84.latlon(target.lat_deg, target.lon_deg).itrs_xyz.km
    sat = one_sat.sats[0]
    coarse_t = np.arange(start, end + 0.5, 10.0)
    coarse_in = _skyfield_off_nadir(sat, tgt, coarse_t) <= 30.0
    ref = []
    for a, b in _runs(coarse_in):
        fine_t = np.arange(max(start, coarse_t[a] - 10.0), min(end, coarse_t[b] + 10.0) + 0.5)
        fine_in = _skyfield_off_nadir(sat, tgt, fine_t) <= 30.0
        for i, j in _runs(fine_in):
            # Only stretches that can hold a collection count as passes.
            if fine_t[j] - fine_t[i] >= COLLECTION_S:
                ref.append((fine_t[i], fine_t[j]))

    assert len(ref) >= 1
    assert len(diag.passes) == len(ref)
    for rec, (ref_start, ref_end) in zip(diag.passes, ref, strict=True):
        assert abs(rec.start_s - ref_start) <= 5.0
        assert abs(rec.end_s - ref_end) <= 5.0


def test_candidates_capped_and_spaced(one_sat, eph_one):
    target, t = _overhead(eph_one, 0, want_daylight=True)
    # A wide limit makes the overhead pass several minutes long, so the cap has to act.
    order = _order(target, t - 900.0, t + 900.0, limit=45.0)
    opps, diag = access.order_access(order, one_sat, eph_one, (t - 900.0, t + 900.0))

    assert diag.geometric_passes == 1
    assert diag.passes[0].end_s - diag.passes[0].start_s > 6 * CANDIDATE_SPACING_S
    assert diag.daylight_passes == 1
    pass_rec = diag.passes[0]
    assert 1 <= len(opps) <= MAX_CANDIDATES_PER_PASS
    assert len(opps) == MAX_CANDIDATES_PER_PASS
    starts = [o.start_s for o in opps]
    assert starts == sorted(starts)
    assert np.all(np.diff(starts) >= CANDIDATE_SPACING_S)
    assert min(o.off_nadir_deg for o in opps) == pytest.approx(pass_rec.min_off_nadir_deg)
    for o in opps:
        assert o.off_nadir_deg <= order.max_off_nadir_deg
        assert o.end_s == o.start_s + COLLECTION_S
        assert pass_rec.start_s <= o.start_s and o.end_s <= pass_rec.end_s
        assert o.id == f"{order.id}:SAT-06:{int(o.start_s)}"
        assert o.sat_id == "SAT-06"
        assert isinstance(o.los, tuple) and len(o.los) == 3
        assert math.isclose(math.hypot(*o.los), 1.0, rel_tol=1e-9)
        idx = int(np.searchsorted(eph_one.times_s, o.start_s, side="right")) - 1
        assert o.rev == int(eph_one.rev[0, idx])
        assert isinstance(o.rev, int)
        sun = geometry.sun_elevation_deg(target.lat_deg, target.lon_deg, np.array([o.start_s]))
        assert sun[0] >= MIN_SUN_ELEVATION_DEG


def test_night_pass_counts_geometric_not_daylight(one_sat, eph_one):
    target, t = _overhead(eph_one, 0, want_daylight=False)
    order = _order(target, t - 900.0, t + 900.0)
    opps, diag = access.order_access(order, one_sat, eph_one, (t - 900.0, t + 900.0))
    assert opps == []
    assert diag.geometric_passes == 1
    assert diag.daylight_passes == 0


def test_window_edge_cutting_pass_below_collection_is_not_counted(one_sat, eph_one):
    target, t = _overhead(eph_one, 0, want_daylight=True)
    _o, full = access.order_access(
        _order(target, t - 900.0, t + 900.0), one_sat, eph_one, (t - 900.0, t + 900.0)
    )
    end = full.passes[0].end_s
    # The window keeps only the last 14 s of a sunlit pass: in limit, but no room to collect.
    order = _order(target, end - 13.0, t + 900.0)
    opps, diag = access.order_access(order, one_sat, eph_one, (t - DAY, t + DAY))
    assert opps == []
    assert diag.geometric_passes == 0
    assert diag.daylight_passes == 0
    # One second more fits exactly one collection.
    order = _order(target, end - COLLECTION_S, t + 900.0)
    opps, diag = access.order_access(order, one_sat, eph_one, (t - DAY, t + DAY))
    assert len(opps) == 1 and opps[0].end_s == end
    assert diag.geometric_passes == diag.daylight_passes == 1


def test_as_of_drops_pass_cut_by_now_below_a_collection(one_sat, eph_one):
    target, t = _overhead(eph_one, 0, want_daylight=True)
    order = _order(target, t - 900.0, t + 900.0)
    opps, diag = access.order_access(order, one_sat, eph_one, (t - 900.0, t + 900.0))
    now = diag.passes[0].end_s - 10.0
    w_opps, w_diags = access.as_of({"ORD-1": opps}, {"ORD-1": diag}, now, t + DAY, {})
    assert w_opps["ORD-1"] == []
    assert w_diags["ORD-1"].geometric_passes == 0
    assert w_diags["ORD-1"].daylight_passes == 0


def _assert_invariant(opps, diags):
    for order_id, items in opps.items():
        d = diags[order_id]
        assert (len(items) == 0) == (d.daylight_passes == 0), order_id
        assert d.daylight_passes <= d.geometric_passes, order_id
        assert all(p.candidate_starts for p in d.passes), order_id


def test_access_invariant_over_random_orders(fleet, eph_all, anchor):
    rng = np.random.default_rng(20261203)
    orders = []
    for n in range(300):
        start = anchor + rng.uniform(0.0, DAY)
        length = float(np.exp(rng.uniform(np.log(30.0), np.log(DAY))))
        target = Target(float(rng.uniform(-80.0, 80.0)), float(rng.uniform(-180.0, 180.0)))
        orders.append(_order(target, start, start + length, f"ORD-{n}", rng.uniform(10.0, 45.0)))
    horizon = (anchor, anchor + DAY)
    opps, diags = access.access_for_orders(orders, fleet, eph_all, horizon)
    _assert_invariant(opps, diags)
    assert sum(d.geometric_passes > d.daylight_passes for d in diags.values()) > 0
    assert sum(len(v) > 0 for v in opps.values()) > 0

    for _ in range(5):
        now = anchor + rng.uniform(0.0, DAY)
        end = now + rng.uniform(600.0, DAY)
        keep = {}
        for order_id, items in opps.items():
            if items and rng.random() < 0.3:
                keep[order_id] = items[int(rng.integers(len(items)))].id
        w_opps, w_diags = access.as_of(opps, diags, now, end, keep)
        _assert_invariant(w_opps, w_diags)
        for order_id, items in w_opps.items():
            assert all(
                (o.start_s >= now and o.end_s <= end) or o.id == keep.get(order_id) for o in items
            )


def test_polar_target_has_no_access(fleet, eph_all, anchor):
    order = _order(Target(89.5, 0.0), anchor, anchor + DAY)
    opps, diag = access.order_access(order, fleet, eph_all, (anchor, anchor + DAY))
    assert diag.geometric_passes == 0
    assert opps == []


def test_window_clipped_to_horizon(one_sat, eph_one):
    target, t = _overhead(eph_one, 0, want_daylight=True)
    order = _order(target, t - 900.0, t + 900.0)
    _full, full_diag = access.order_access(order, one_sat, eph_one, (t - 900.0, t + 900.0))
    full_pass = full_diag.passes[0]
    assert full_pass.start_s < t < full_pass.end_s

    horizon = (t - 900.0, t)  # the horizon ends in the middle of the pass
    opps, diag = access.order_access(order, one_sat, eph_one, horizon)
    assert opps
    assert all(horizon[0] <= o.start_s and o.end_s <= horizon[1] for o in opps)
    assert diag.geometric_passes == 1
    assert diag.passes[0].end_s <= horizon[1]
    assert diag.passes[0].start_s == full_pass.start_s


def test_horizon_beyond_ephemeris_is_clipped(one_sat, eph_one, anchor):
    order = _order(Target(40.0, -100.0), anchor - DAY, anchor + 2 * DAY)
    opps, diag = access.order_access(order, one_sat, eph_one, (anchor - DAY, anchor + 2 * DAY))
    lo, hi = eph_one.times_s[0], eph_one.times_s[-1]
    assert all(lo <= o.start_s and o.end_s <= hi for o in opps)
    assert all(lo <= p.start_s and p.end_s <= hi for p in diag.passes)


def test_as_of_mid_day(fleet, eph_all, anchor):
    i9 = int(np.argmin(np.abs(eph_all.times_s - (anchor + 9 * 3600.0))))
    t9 = float(eph_all.times_s[i9])
    sunlit = []
    for s in range(len(fleet.sats)):
        tgt = _subsat(eph_all.ecef_km[s, i9])
        if geometry.sun_elevation_deg(tgt.lat_deg, tgt.lon_deg, np.array([t9]))[0] > 20.0:
            sunlit.append(tgt)
    early = _order(sunlit[0], t9 - 900.0, t9 + 900.0, "ORD-EARLY")
    early_only = _order(sunlit[1], t9 - 900.0, t9 + 900.0, "ORD-GONE")
    # Local time is close to UTC at longitude 0, so there is daylight on both sides of 13:00.
    day = _order(Target(40.0, 0.0), anchor, anchor + DAY, "ORD-DAY")
    horizon = (anchor, anchor + DAY)
    opps, diags = access.access_for_orders([early, early_only, day], fleet, eph_all, horizon)

    now = anchor + 13 * 3600.0
    assert diags["ORD-EARLY"].geometric_passes >= 1
    assert diags["ORD-GONE"].geometric_passes >= 1
    assert any(o.start_s < now for o in opps["ORD-DAY"])
    assert any(o.start_s >= now for o in opps["ORD-DAY"])
    kept = opps["ORD-EARLY"][0]

    w_opps, w_diags = access.as_of(opps, diags, now, anchor + DAY, {"ORD-EARLY": kept.id})

    assert set(w_opps) == set(opps) and set(w_diags) == set(diags)
    assert w_opps["ORD-EARLY"] == [kept]
    assert w_opps["ORD-GONE"] == []
    assert w_diags["ORD-GONE"].geometric_passes == 0
    assert w_opps["ORD-DAY"]
    assert all(o.start_s >= now for o in w_opps["ORD-DAY"])
    assert all(p.end_s > now for p in w_diags["ORD-DAY"].passes)
    # The inputs are not modified.
    assert any(o.start_s < now for o in opps["ORD-DAY"])


def test_as_of_drops_opportunities_ending_after_horizon(one_sat, eph_one):
    target, t = _overhead(eph_one, 0, want_daylight=True)
    order = _order(target, t - 900.0, t + 900.0)
    opps, diag = access.order_access(order, one_sat, eph_one, (t - 900.0, t + 900.0))
    w_opps, w_diags = access.as_of({"ORD-1": opps}, {"ORD-1": diag}, t - 900.0, t, {})
    assert w_opps["ORD-1"]
    assert all(o.end_s <= t for o in w_opps["ORD-1"])
    assert len(w_opps["ORD-1"]) < len(opps)
    assert w_diags["ORD-1"].geometric_passes == 1


@pytest.fixture(scope="module")
def eph_72h(fleet, anchor):
    return orbits.propagate(fleet, anchor, anchor + 3 * DAY, 30.0)


@pytest.mark.slow
def test_single_order_under_300ms(fleet, eph_72h, anchor):
    order = _order(Target(40.0, -100.0), anchor + 6 * 3600.0, anchor + 54 * 3600.0)
    horizon = (anchor, anchor + 3 * DAY)
    first = time.perf_counter()
    opps, _diag = access.order_access(order, fleet, eph_72h, horizon)
    first_s = time.perf_counter() - first
    warm = []
    for _ in range(5):
        t0 = time.perf_counter()
        access.order_access(order, fleet, eph_72h, horizon)
        warm.append(time.perf_counter() - t0)
    print(f"single order access: first {first_s * 1000:.1f} ms, warm {min(warm) * 1000:.1f} ms")
    assert opps
    assert first_s < 0.3


def test_short_near_nadir_pass_between_coarse_samples_is_found(fleet, anchor):
    # The lowest satellite moves fast in angle near the nadir: with an 8 degree limit and the
    # target under the track halfway between two 30 s samples, both samples are outside the
    # coarse margin, yet the pass is long enough for a collection.
    low = Fleet(sats=(fleet.by_id("SAT-03"),), epoch_s=fleet.epoch_s, source=fleet.source)
    eph = orbits.propagate(low, anchor, anchor + 3600.0, 30.0)
    t = float(eph.times_s[60]) + 15.0
    target = _subsat(orbits.propagate_one(low.sats[0], np.array([t]))[0])
    tgt = geometry.geodetic_to_ecef(target.lat_deg, target.lon_deg)
    assert geometry.off_nadir_deg(eph.ecef_km[0, 60:62], tgt).min() > 8.0 + 3.0

    order = _order(target, anchor, anchor + 3600.0, limit=8.0)
    _opps, diag = access.order_access(order, low, eph, (anchor, anchor + 3600.0))
    assert diag.geometric_passes == 1
    assert diag.passes[0].start_s <= t <= diag.passes[0].end_s


def test_fractional_window_keeps_passes_and_opportunities_inside(one_sat, eph_one):
    target, t = _overhead(eph_one, 0, want_daylight=True)
    _o, full = access.order_access(
        _order(target, t - 900.0, t + 900.0), one_sat, eph_one, (t - 900.0, t + 900.0)
    )
    p = full.passes[0]
    # Fractional edges, with the end inside the pass, so the 1 s grid does not land on it.
    for lo_frac, hi_frac in ((0.3, 0.7), (0.7, 0.3), (0.5, 0.5), (0.9, 0.1)):
        w0 = t - 900.0 - lo_frac
        w1 = p.end_s - 30.0 - hi_frac
        opps, diag = access.order_access(_order(target, w0, w1), one_sat, eph_one, (w0, w1))
        assert diag.passes
        for rec in diag.passes:
            assert w0 <= rec.start_s and rec.end_s <= w1
        for o in opps:
            assert w0 <= o.start_s and o.end_s <= w1


def test_ephemeris_must_match_fleet(fleet, eph_one, anchor):
    with pytest.raises(ValueError):
        access.order_access(
            _order(Target(40.0, 0.0), anchor, anchor + DAY), fleet, eph_one, (anchor, anchor + DAY)
        )


def test_as_of_keeps_orders_known_only_to_diagnostics(one_sat, eph_one, anchor):
    _opps, diag = access.order_access(
        _order(Target(40.0, 0.0), anchor, anchor + DAY), one_sat, eph_one, (anchor, anchor + DAY)
    )
    w_opps, w_diags = access.as_of({}, {"ORD-1": diag}, anchor, anchor + DAY, {})
    assert w_opps == {"ORD-1": []}
    assert set(w_diags) == {"ORD-1"}
