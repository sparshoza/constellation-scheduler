from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest

from planner import geometry
from planner.params import SETTLE_S, SLEW_RATE_DEG_S

ROOT = Path(__file__).resolve().parents[2]
R_EARTH = 6371.0
CITIES = {
    "equator": (0.0, 0.0),
    "london": (51.5, -0.13),
    "sydney": (-33.87, 151.2),
    "quito_high": (64.1, -21.9),
    "san_francisco": (37.77, -122.42),
}


def test_geodetic_to_ecef_known_points():
    assert np.allclose(geometry.geodetic_to_ecef(0.0, 0.0), [6378.137, 0.0, 0.0])
    assert np.allclose(geometry.geodetic_to_ecef(0.0, 90.0), [0.0, 6378.137, 0.0], atol=1e-9)
    pole = geometry.geodetic_to_ecef(90.0, 0.0)
    assert np.allclose(pole, [0.0, 0.0, 6356.752314], atol=1e-5)
    assert np.allclose(geometry.geodetic_to_ecef(0.0, 0.0, 600.0)[0], 6978.137)


def test_nadir_point_is_zero_off_nadir():
    target = geometry.geodetic_to_ecef(20.0, 30.0)
    up = target / np.linalg.norm(target)
    sat = target + 600.0 * up
    assert geometry.off_nadir_deg(sat, target) < 0.01


def test_off_nadir_known_offset():
    sat = np.array([R_EARTH + 600.0, 0.0, 0.0])
    # Target 300 km cross-track along the surface, on a spherical Earth of radius R_EARTH.
    phi = 300.0 / R_EARTH
    target = R_EARTH * np.array([math.cos(phi), math.sin(phi), 0.0])
    ref = math.degrees(math.atan2(target[1], sat[0] - target[0]))
    assert geometry.off_nadir_deg(sat, target) == pytest.approx(ref, abs=0.5)


def test_off_nadir_vectorized_shape():
    target = geometry.geodetic_to_ecef(0.0, 0.0)
    sats = np.array([[[7000.0, 0.0, 0.0]] * 4] * 3)
    out = geometry.off_nadir_deg(sats, target)
    assert out.shape == (3, 4)
    assert geometry.line_of_sight(sats, target).shape == (3, 4, 3)


def test_below_horizon_is_inf():
    target = geometry.geodetic_to_ecef(0.0, 0.0)
    sat = np.array([[-7000.0, 0.0, 0.0], [7000.0, 0.0, 0.0]])
    out = geometry.off_nadir_deg(sat, target)
    assert math.isinf(out[0])
    assert math.isfinite(out[1])
    # Over the horizon on the same side: 600 km altitude, 40 degrees of arc away.
    far = (R_EARTH + 600.0) * np.array([math.cos(math.radians(40)), math.sin(math.radians(40)), 0])
    assert math.isinf(geometry.off_nadir_deg(far, target))


def test_line_of_sight_is_unit_toward_target():
    target = geometry.geodetic_to_ecef(10.0, 10.0)
    sat = np.array([7000.0, 1000.0, 500.0])
    los = geometry.line_of_sight(sat, target)
    assert np.linalg.norm(los) == pytest.approx(1.0)
    assert np.allclose(los, (target - sat) / np.linalg.norm(target - sat))


def test_required_gap():
    los = [0.0, 0.0, -1.0]
    assert geometry.required_gap_s(los, los) == pytest.approx(SETTLE_S)
    tilted = [math.sin(math.radians(15)), 0.0, -math.cos(math.radians(15))]
    assert geometry.slew_angle_deg(los, tilted) == pytest.approx(15.0)
    assert geometry.required_gap_s(los, tilted) == pytest.approx(SETTLE_S + 15.0 / SLEW_RATE_DEG_S)
    assert geometry.required_gap_s(los, tilted) == pytest.approx(20.0)


def noaa_sun_elevation_deg(lat_deg: float, lon_deg: float, unix_s: float) -> float:
    """Independent oracle: NOAA solar calculator (Meeus ch. 25 with the equation of time),
    geometric elevation, no refraction. Different formulation from the implementation."""
    jd = unix_s / 86400.0 + 2440587.5
    t = (jd - 2451545.0) / 36525.0
    l0 = (280.46646 + t * (36000.76983 + t * 0.0003032)) % 360.0
    m = 357.52911 + t * (35999.05029 - 0.0001537 * t)
    mr = math.radians(m)
    e = 0.016708634 - t * (0.000042037 + 0.0000001267 * t)
    c = (
        math.sin(mr) * (1.914602 - t * (0.004817 + 0.000014 * t))
        + math.sin(2 * mr) * (0.019993 - 0.000101 * t)
        + math.sin(3 * mr) * 0.000289
    )
    true_long = l0 + c
    omega = 125.04 - 1934.136 * t
    app_long = true_long - 0.00569 - 0.00478 * math.sin(math.radians(omega))
    eps0 = 23.0 + (26.0 + (21.448 - t * (46.815 + t * (0.00059 - t * 0.001813))) / 60.0) / 60.0
    eps = eps0 + 0.00256 * math.cos(math.radians(omega))
    decl = math.asin(math.sin(math.radians(eps)) * math.sin(math.radians(app_long)))
    y = math.tan(math.radians(eps / 2.0)) ** 2
    l0r = math.radians(l0)
    eq_time_min = 4.0 * math.degrees(
        y * math.sin(2 * l0r)
        - 2 * e * math.sin(mr)
        + 4 * e * y * math.sin(mr) * math.cos(2 * l0r)
        - 0.5 * y * y * math.sin(4 * l0r)
        - 1.25 * e * e * math.sin(2 * mr)
    )
    utc_min = (unix_s % 86400.0) / 60.0
    true_solar_min = (utc_min + eq_time_min + 4.0 * lon_deg) % 1440.0
    hour_angle = math.radians(true_solar_min / 4.0 - 180.0)
    lat = math.radians(lat_deg)
    cos_zen = math.sin(lat) * math.sin(decl) + math.cos(lat) * math.cos(decl) * math.cos(hour_angle)
    return 90.0 - math.degrees(math.acos(max(-1.0, min(1.0, cos_zen))))


def test_sun_elevation_matches_independent_noaa_algorithm():
    start = 1.7e9 + 123456.0  # arbitrary instant; the 48 hourly samples span two days
    times = start + 3600.0 * np.arange(48)
    worst = 0.0
    for lat, lon in CITIES.values():
        got = geometry.sun_elevation_deg(lat, lon, times)
        assert got.shape == (48,)
        ref = np.array([noaa_sun_elevation_deg(lat, lon, float(x)) for x in times])
        worst = max(worst, float(np.abs(got - ref).max()))
    assert worst < 0.1


def test_sun_elevation_sanity():
    # Equinox noon at the equator on the prime meridian: sun nearly overhead.
    noon = 1.7e9
    noon = math.floor(noon / 86400.0) * 86400.0 + 12 * 3600.0
    t = np.array([noon])
    assert geometry.sun_elevation_deg(0.0, 0.0, t)[0] > 55.0
    assert geometry.sun_elevation_deg(0.0, 180.0, t)[0] < -55.0


def test_sun_elevation_matches_skyfield_when_ephemeris_is_local():
    bsp = ROOT / "de421.bsp"
    if not bsp.exists():
        pytest.skip("de421.bsp not present locally; tests never download it (NOAA oracle runs)")
    from skyfield.api import Loader, wgs84

    ld = Loader(str(ROOT))
    ts = ld.timescale(builtin=True)
    planets = ld("de421.bsp")
    times = 1.7e9 + 3600.0 * np.arange(48)
    stamps = times.astype("datetime64[s]").astype(object)
    t = ts.utc(
        [d.year for d in stamps],
        [d.month for d in stamps],
        [d.day for d in stamps],
        [d.hour for d in stamps],
        [d.minute for d in stamps],
        [d.second for d in stamps],
    )
    for lat, lon in CITIES.values():
        site = planets["earth"] + wgs84.latlon(lat, lon)
        alt = site.at(t).observe(planets["sun"]).apparent().altaz()[0].degrees
        got = geometry.sun_elevation_deg(lat, lon, times)
        assert np.abs(got - alt).max() < 0.1
