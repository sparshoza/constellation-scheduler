"""Orbit snapshots and the CelesTrak policy guard.

This module is imported on request paths, so it must not load backend.fleet.celestrak at import
time. refresh_orbits imports it inside the function.
"""

from __future__ import annotations

import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Literal

import yaml
from django.db import transaction

from backend.fleet.models import FetchAttempt, OrbitSnapshot
from planner.orbits import load_fleet, propagate
from planner.params import COARSE_STEP_S, PRESET_SPAN_H

if TYPE_CHECKING:
    from backend.fleet.celestrak import HttpGet
    from planner.model import Ephemeris, Fleet

RefreshOutcome = Literal["fetched", "skipped_recent", "skipped_backoff", "failed"]

MIN_INTERVAL = timedelta(hours=2)
FIXTURE_DIR = Path(__file__).resolve().parents[2] / "fixtures" / "orbits"

# Ephemerides are about 20 MB each, so only the few most recent are kept.
MAX_CACHED_EPHEMERIDES = 2

_fleet_cache: dict[int, Fleet] = {}
_ephemeris_cache: dict[tuple[int, float], Ephemeris] = {}
# Guards cache fills and evictions when one process serves requests on several threads.
_cache_lock = threading.Lock()


def clear_fleet_cache() -> None:
    with _cache_lock:
        _fleet_cache.clear()
        _ephemeris_cache.clear()


def _fleet_yaml() -> list[dict]:
    return yaml.safe_load((FIXTURE_DIR / "fleet.yaml").read_text(encoding="utf-8"))


def _parse(snapshot_csv: str, source: str) -> Fleet:
    return load_fleet(snapshot_csv, _fleet_yaml(), source)


def _epoch_range(fleet: Fleet) -> tuple[datetime, datetime]:
    epochs = []
    for sat in fleet.sats:
        epoch = datetime.fromisoformat(sat.omm["EPOCH"])
        epochs.append(epoch if epoch.tzinfo else epoch.replace(tzinfo=UTC))
    return min(epochs), max(epochs)


def ensure_fixture_snapshot() -> OrbitSnapshot:
    """Return the fixture snapshot, creating it once. Dated at its newest epoch so any
    downloaded snapshot is newer."""
    existing = OrbitSnapshot.objects.filter(source=OrbitSnapshot.SOURCE_FIXTURE).first()
    if existing is not None:
        return existing
    csv_path = sorted(FIXTURE_DIR.glob("resource-*.csv"))[-1]
    csv_text = csv_path.read_text(encoding="utf-8")
    fleet = _parse(csv_text, f"CelesTrak GROUP=RESOURCE, {csv_path.name}")
    epoch_min, epoch_max = _epoch_range(fleet)
    return OrbitSnapshot.objects.create(
        fetched_at=epoch_max,
        source=OrbitSnapshot.SOURCE_FIXTURE,
        source_url="",
        csv_text=csv_text,
        epoch_min=epoch_min,
        epoch_max=epoch_max,
        is_good=True,
    )


def current_fleet() -> tuple[Fleet, OrbitSnapshot]:
    snapshot = OrbitSnapshot.objects.filter(is_good=True).order_by("-fetched_at", "-id").first()
    if snapshot is None:
        snapshot = ensure_fixture_snapshot()
    return fleet_for_snapshot(snapshot), snapshot


def fleet_for_snapshot(snapshot: OrbitSnapshot) -> Fleet:
    """The fleet of one stored snapshot, parsed once per process."""
    fleet = _fleet_cache.get(snapshot.id)
    if fleet is None:
        label = f"CelesTrak GROUP=RESOURCE, epoch {snapshot.epoch_max:%Y-%m-%d %H:%M} UTC"
        fleet = _parse(snapshot.csv_text, label)
        with _cache_lock:
            fleet = _fleet_cache.setdefault(snapshot.id, fleet)
    return fleet


def preset_ephemeris(snapshot: OrbitSnapshot, anchor_s: float) -> Ephemeris:
    """The coarse ephemeris over one preset span [anchor, anchor + PRESET_SPAN_H], cached per
    process by (snapshot id, anchor). Every solve, dry run, rush pick and capacity count for a
    preset uses this one ephemeris, so revolution keys agree."""
    key = (snapshot.id, float(anchor_s))
    eph = _ephemeris_cache.get(key)
    if eph is None:
        fleet = fleet_for_snapshot(snapshot)
        eph = propagate(fleet, anchor_s, anchor_s + PRESET_SPAN_H * 3600.0, COARSE_STEP_S)
        with _cache_lock:
            if key in _ephemeris_cache:  # another thread filled it meanwhile
                return _ephemeris_cache[key]
            while len(_ephemeris_cache) >= MAX_CACHED_EPHEMERIDES:
                _ephemeris_cache.pop(next(iter(_ephemeris_cache)))
            _ephemeris_cache[key] = eph
    return eph


def refresh_orbits(now: datetime, http_get: HttpGet | None = None) -> RefreshOutcome:
    """Download one CelesTrak snapshot if policy allows. Never call from a request."""
    from backend.fleet import celestrak

    latest = FetchAttempt.objects.order_by("-at", "-id").first()
    if latest is not None and now - latest.at < MIN_INTERVAL:
        return "skipped_recent"
    if latest is not None and latest.skip_next_daily:
        latest.skip_next_daily = False
        latest.save(update_fields=["skip_next_daily"])
        return "skipped_backoff"

    attempt = FetchAttempt.objects.create(at=now)
    result = celestrak.fetch_resource_csv(http_get)
    attempt.status_code = result.status_code
    attempt.error = result.error
    code = result.status_code
    attempt.skip_next_daily = code is not None and (code == 403 or code >= 500)

    if code != 200:
        attempt.save()
        return "failed"

    try:
        fleet = _parse(result.text, "CelesTrak GROUP=RESOURCE")
        epoch_min, epoch_max = _epoch_range(fleet)
    except Exception as err:  # a malformed body must never replace the last good snapshot
        attempt.error = f"unparseable CSV: {type(err).__name__}"
        attempt.save()
        return "failed"

    with transaction.atomic():
        attempt.save()
        OrbitSnapshot.objects.create(
            fetched_at=now,
            source=OrbitSnapshot.SOURCE_CELESTRAK,
            source_url=celestrak.URL,
            csv_text=result.text,
            epoch_min=epoch_min,
            epoch_max=epoch_max,
            is_good=True,
        )
    return "fetched"
