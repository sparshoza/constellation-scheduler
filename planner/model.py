"""Plain data types for the fleet and its propagated ephemeris."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class FleetSat:
    sat_id: str
    norad: int
    name: str
    omm: dict[str, str]


@dataclass(frozen=True)
class Fleet:
    sats: tuple[FleetSat, ...]
    epoch_s: float
    source: str

    def by_id(self, sat_id: str) -> FleetSat:
        for sat in self.sats:
            if sat.sat_id == sat_id:
                return sat
        raise KeyError(sat_id)


@dataclass(frozen=True)
class Ephemeris:
    """Positions for S satellites at T times.

    times_s: (T,) Unix seconds UTC. teme_km, ecef_km: (S, T, 3). rev: (S, T) int, the count of
    ascending-node crossings since the first sample.
    """

    times_s: np.ndarray
    teme_km: np.ndarray
    ecef_km: np.ndarray
    rev: np.ndarray
