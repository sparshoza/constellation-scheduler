"""Plain data types for the fleet and its propagated ephemeris."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

import numpy as np

from planner.params import DEFAULT_MAX_OFF_NADIR_DEG, VALUE_BY_PRIORITY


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


@dataclass(frozen=True)
class Target:
    lat_deg: float
    lon_deg: float


@dataclass(frozen=True)
class OrderSpec:
    id: str
    name: str
    target: Target
    window_start_s: float
    window_end_s: float
    priority: int
    max_off_nadir_deg: float = DEFAULT_MAX_OFF_NADIR_DEG

    @property
    def value(self) -> int:
        return VALUE_BY_PRIORITY[self.priority]


@dataclass(frozen=True)
class Opportunity:
    """One candidate collection: satellite, 15 s slot, off-nadir angle and line of sight.

    los is the unit vector from the satellite to the target at start, in ECEF. rev is the
    revolution key from the coarse ephemeris the opportunity was computed on.
    """

    id: str
    order_id: str
    sat_id: str
    start_s: float
    end_s: float
    off_nadir_deg: float
    los: tuple[float, float, float]
    rev: int


@dataclass(frozen=True)
class PassRecord:
    """One satellite pass over the target that can hold at least one collection.

    candidate_starts: every collection start the pass offers, day or night.
    daylight_starts: the starts that became opportunities (sunlit, capped per pass).
    """

    sat_id: str
    start_s: float
    end_s: float
    min_off_nadir_deg: float
    candidate_starts: tuple[float, ...]
    daylight_starts: tuple[float, ...]

    @property
    def daylight(self) -> bool:
        return bool(self.daylight_starts)


@dataclass(frozen=True)
class AccessDiagnostics:
    """Per-pass records for one order, kept as records so they can be re-windowed.

    Only passes that can hold a collection are recorded: an in-limit stretch too short for
    one 15 s collection inside the window and horizon is not access at all. So an order has
    opportunities iff daylight_passes > 0, and daylight_passes <= geometric_passes.
    """

    passes: tuple[PassRecord, ...]

    @property
    def geometric_passes(self) -> int:
        return len(self.passes)

    @property
    def daylight_passes(self) -> int:
        return sum(1 for p in self.passes if p.daylight)


@dataclass(frozen=True)
class Assignment:
    """One order placed on one opportunity."""

    order_id: str
    opportunity_id: str
    sat_id: str
    start_s: float
    end_s: float
    off_nadir_deg: float


@dataclass(frozen=True)
class SolveInput:
    """Everything a solver needs.

    previous maps order id to the previous opportunity id for orders currently scheduled or
    moved. frozen holds the order ids whose previous start is inside the frozen window.
    horizon_end_s is the end of the planned interval (opportunities were windowed to it);
    reasons name it when an order's window runs past it.
    """

    orders: list[OrderSpec]
    opportunities: dict[str, list[Opportunity]]
    previous: dict[str, str]
    frozen: set[str]
    now_s: float
    horizon_end_s: float = math.inf


@dataclass(frozen=True)
class SolveResult:
    solver: Literal["CPSAT", "GREEDY"]
    status: str
    assignments: dict[str, Assignment]
    value: int
    objective: int | None
    best_bound: float | None
    solve_ms: float


Status = Literal["SUBMITTED", "SCHEDULED", "MOVED", "REJECTED"]


@dataclass(frozen=True)
class Reason:
    """Why an order has its status: a code, plain JSON facts, and the sentence shown to users."""

    code: str
    facts: dict
    text: str


@dataclass(frozen=True)
class OrderState:
    """An order's status before a solve. opportunity_id is its slot in the previous plan."""

    order_id: str
    status: Status
    opportunity_id: str | None
    reason: Reason | None


@dataclass(frozen=True)
class Decision:
    """An order's status after a solve. changed is True iff its status or slot changed."""

    order_id: str
    status: Status
    opportunity_id: str | None
    reason: Reason
    changed: bool
