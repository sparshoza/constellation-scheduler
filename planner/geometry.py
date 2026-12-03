"""Frame conversions. Pure numpy."""

from __future__ import annotations

import numpy as np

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
