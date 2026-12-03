"""Capacity per satellite and time bucket: collections planned against the theoretical limit.

A satellite can fly at most MAX_PER_REV collections per revolution. Revolutions come from the
coarse ephemeris: a revolution runs from one ascending-node crossing (the first sample whose
rev key is higher) to the next. The ephemeris cuts the first and last revolution short, so
those two are taken to last one orbital period (from the mean motion) before the first
crossing and after the last one.

limit for a bucket = floor(MAX_PER_REV * sum over revolutions of overlap / revolution length),
so a revolution half inside the bucket adds half its slots. The proration is an average: a
bucket can hold more planned collections than its limit when they bunch on a revolution that
is mostly inside a neighbouring bucket. planned is not clamped.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass

import numpy as np

from planner.model import Assignment, Ephemeris, Fleet, FleetSat
from planner.params import MAX_PER_REV

_EPS = 1e-9


@dataclass(frozen=True)
class FleetDay:
    start_s: float
    end_s: float
    planned: int
    limit: int


@dataclass(frozen=True)
class CapacityBucket:
    sat_id: str
    start_s: float
    end_s: float
    planned: int
    limit: int


def _revolutions(rev: np.ndarray, times: np.ndarray, period_s: float) -> list[tuple[float, float]]:
    """(start, end) of every revolution the ephemeris touches, edge ones padded by a period."""
    crossings = times[1:][np.diff(rev) > 0]
    if len(crossings) == 0:
        return [(float(times[0]), float(times[0]) + period_s)]
    bounds = [float(crossings[0]) - period_s, *(float(c) for c in crossings)]
    bounds.append(float(crossings[-1]) + period_s)
    return list(zip(bounds[:-1], bounds[1:], strict=True))


def capacity(
    assignments: Iterable[Assignment],
    eph: Ephemeris,
    fleet: Fleet,
    start_s: float,
    end_s: float,
    bucket_h: int = 6,
) -> list[CapacityBucket]:
    """Buckets of bucket_h hours from start_s (the last one clipped to end_s), per satellite in
    fleet order. planned counts assignments starting inside [bucket start, bucket end)."""
    times = eph.times_s
    _check(eph, fleet, start_s, end_s)
    spans = _spans(start_s, end_s, bucket_h * 3600.0)

    starts: dict[str, list[float]] = {}
    for a in assignments:
        starts.setdefault(a.sat_id, []).append(a.start_s)

    out: list[CapacityBucket] = []
    for s, sat in enumerate(fleet.sats):
        revs = _revolutions(eph.rev[s], times, _period(sat))
        mine = starts.get(sat.sat_id, [])
        for b0, b1 in spans:
            out.append(
                CapacityBucket(
                    sat_id=sat.sat_id,
                    start_s=float(b0),
                    end_s=float(b1),
                    planned=sum(1 for t in mine if b0 <= t < b1),
                    limit=math.floor(MAX_PER_REV * _revs_in(revs, b0, b1) + _EPS),
                )
            )
    return out


def fleet_daily(
    assignments: Iterable[Assignment],
    eph: Ephemeris,
    fleet: Fleet,
    start_s: float,
    end_s: float,
) -> list[FleetDay]:
    """Fleet-wide totals per 24 h from start_s (the last day clipped to end_s).

    limit = floor(MAX_PER_REV * prorated revolutions of every satellite in the day), rounded
    once for the whole fleet, so it is not the sum of floored per-satellite buckets.
    """
    times = eph.times_s
    _check(eph, fleet, start_s, end_s)
    spans = _spans(start_s, end_s, 86400.0)
    revs = [_revolutions(eph.rev[s], times, _period(sat)) for s, sat in enumerate(fleet.sats)]
    starts = [a.start_s for a in assignments]
    return [
        FleetDay(
            start_s=float(d0),
            end_s=float(d1),
            planned=sum(1 for t in starts if d0 <= t < d1),
            limit=math.floor(MAX_PER_REV * sum(_revs_in(r, d0, d1) for r in revs) + _EPS),
        )
        for d0, d1 in spans
    ]


def _period(sat: FleetSat) -> float:
    return 86400.0 / float(sat.omm["MEAN_MOTION"])


def _revs_in(revs: list[tuple[float, float]], b0: float, b1: float) -> float:
    return sum(max(0.0, min(r1, b1) - max(r0, b0)) / (r1 - r0) for r0, r1 in revs if r1 > r0)


def _spans(start_s: float, end_s: float, step: float) -> list[tuple[float, float]]:
    edges = list(np.arange(start_s, end_s, step, dtype=float)) + [end_s]
    return list(zip(edges[:-1], edges[1:], strict=True))


def _check(eph: Ephemeris, fleet: Fleet, start_s: float, end_s: float) -> None:
    times = eph.times_s
    if start_s < float(times[0]) or end_s > float(times[-1]) or end_s <= start_s:
        raise ValueError("capacity range must lie inside the ephemeris span")
    if eph.rev.shape[0] != len(fleet.sats):
        raise ValueError(
            f"ephemeris has {eph.rev.shape[0]} satellites, fleet has {len(fleet.sats)}"
        )


__all__ = ["CapacityBucket", "FleetDay", "capacity", "fleet_daily"]
