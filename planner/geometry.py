"""Frame conversions. Pure numpy."""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np

from planner.params import SETTLE_S, SLEW_RATE_DEG_S

WGS84_A_KM = 6378.137
WGS84_F = 1.0 / 298.257223563
WGS84_B_KM = WGS84_A_KM * (1.0 - WGS84_F)
WGS84_E2 = WGS84_F * (2.0 - WGS84_F)

UNIX_JD = 2440587.5
J2000_JD = 2451545.0


def gmst_rad(times_s: np.ndarray) -> np.ndarray:
    """Greenwich mean sidereal time (IAU 1982), treating UTC as UT1."""
    t = np.asarray(times_s, dtype=float)
    whole = np.floor(t / 86400.0)
    frac = (t - whole * 86400.0) / 86400.0
    days = (UNIX_JD - J2000_JD) + whole + frac
    c = days / 36525.0
    seconds = (
        67310.54841 + (876600.0 * 3600.0 + 8640184.812866) * c + 0.093104 * c**2 - 6.2e-6 * c**3
    )
    return np.mod(np.deg2rad(seconds / 240.0), 2.0 * np.pi)


def teme_to_ecef(teme_km: np.ndarray, times_s: np.ndarray) -> np.ndarray:
    """Rotate TEME positions (..., T, 3) about z by GMST. Polar motion is ignored."""
    theta = gmst_rad(times_s)
    c, s = np.cos(theta), np.sin(theta)
    x, y, z = teme_km[..., 0], teme_km[..., 1], teme_km[..., 2]
    return np.stack([c * x + s * y, -s * x + c * y, z], axis=-1)


def geodetic_to_ecef(lat_deg: float, lon_deg: float, alt_km: float = 0.0) -> np.ndarray:
    """WGS84 geodetic position to ECEF kilometres, shape (3,)."""
    lat, lon = np.deg2rad(lat_deg), np.deg2rad(lon_deg)
    sin_lat = np.sin(lat)
    n = WGS84_A_KM / np.sqrt(1.0 - WGS84_E2 * sin_lat**2)
    return np.array(
        [
            (n + alt_km) * np.cos(lat) * np.cos(lon),
            (n + alt_km) * np.cos(lat) * np.sin(lon),
            (n * (1.0 - WGS84_E2) + alt_km) * sin_lat,
        ]
    )


def line_of_sight(sat_ecef_km: np.ndarray, target_ecef_km: np.ndarray) -> np.ndarray:
    """Unit vectors from the satellite to the target, shape (..., 3)."""
    d = np.asarray(target_ecef_km, dtype=float) - np.asarray(sat_ecef_km, dtype=float)
    return d / np.linalg.norm(d, axis=-1, keepdims=True)


def off_nadir_deg(sat_ecef_km: np.ndarray, target_ecef_km: np.ndarray) -> np.ndarray:
    """Angle at the satellite between nadir (toward Earth centre) and the target.

    Returns inf where the target cannot be seen: the satellite is below the target's local
    horizon, judged against the WGS84 ellipsoid normal at the target (so the line of sight
    is blocked by the Earth, to within the small difference from the exact occlusion test).
    """
    sat = np.asarray(sat_ecef_km, dtype=float)
    target = np.asarray(target_ecef_km, dtype=float)
    los = line_of_sight(sat, target)
    nadir = -sat / np.linalg.norm(sat, axis=-1, keepdims=True)
    cos_angle = np.clip(np.sum(los * nadir, axis=-1), -1.0, 1.0)
    angle = np.degrees(np.arccos(cos_angle))
    normal = np.array(
        [target[0] / WGS84_A_KM**2, target[1] / WGS84_A_KM**2, target[2] / WGS84_B_KM**2]
    )
    normal = normal / np.linalg.norm(normal)
    visible = np.sum((sat - target) * normal, axis=-1) > 0.0
    return np.where(visible, angle, np.inf)


def sun_elevation_deg(lat_deg: float, lon_deg: float, times_s: np.ndarray) -> np.ndarray:
    """Geometric solar elevation in degrees (no refraction).

    Low-precision solar position from the Astronomical Almanac, good to about 0.01 degrees.
    """
    t = np.asarray(times_s, dtype=float)
    n = t / 86400.0 + (UNIX_JD - J2000_JD)
    mean_long = np.deg2rad(np.mod(280.460 + 0.9856474 * n, 360.0))
    anomaly = np.deg2rad(np.mod(357.528 + 0.9856003 * n, 360.0))
    ecl_long = (
        mean_long + np.deg2rad(1.915) * np.sin(anomaly) + np.deg2rad(0.020) * np.sin(2 * anomaly)
    )
    obliquity = np.deg2rad(23.439 - 0.0000004 * n)
    ra = np.arctan2(np.cos(obliquity) * np.sin(ecl_long), np.cos(ecl_long))
    dec = np.arcsin(np.sin(obliquity) * np.sin(ecl_long))
    hour_angle = gmst_rad(t) + np.deg2rad(lon_deg) - ra
    lat = np.deg2rad(lat_deg)
    sin_el = np.sin(lat) * np.sin(dec) + np.cos(lat) * np.cos(dec) * np.cos(hour_angle)
    return np.degrees(np.arcsin(np.clip(sin_el, -1.0, 1.0)))


def slew_angle_deg(los_a: Sequence[float], los_b: Sequence[float]) -> float:
    """Angle in degrees between two line-of-sight vectors."""
    a = np.asarray(los_a, dtype=float)
    b = np.asarray(los_b, dtype=float)
    cos_angle = np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b))
    return float(np.degrees(np.arccos(np.clip(cos_angle, -1.0, 1.0))))


def required_gap_s(los_a: Sequence[float], los_b: Sequence[float]) -> float:
    """Minimum time between two collections: settle time plus slew time."""
    return SETTLE_S + slew_angle_deg(los_a, los_b) / SLEW_RATE_DEG_S
