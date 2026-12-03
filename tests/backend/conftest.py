"""Shared fixtures for the sandbox tests: one preset built per test session.

Building a preset costs several seconds of access computation, so it is built once, in a
transaction that is rolled back, and its field values are kept in memory. The preset fixture
then inserts the snapshot and preset rows with fixed ids in each test, which also works for
transaction=True tests (those flush every table on teardown).
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
from django.db import transaction

from backend.fleet import services as fleet_services
from backend.fleet.models import OrbitSnapshot

DAY = date(2026, 12, 4)
ANCHOR = datetime(2026, 12, 4, tzinfo=UTC)
NOW = ANCHOR + timedelta(hours=6)
SNAPSHOT_ID = 900001
PRESET_ID = 900001

_JSON_FIELDS = ("orders_json", "opportunities_json", "diagnostics_json")


def fixture_snapshot() -> OrbitSnapshot:
    """The committed orbit fixture as a snapshot row with a fixed id (created if missing)."""
    existing = OrbitSnapshot.objects.filter(id=SNAPSHOT_ID).first()
    if existing is not None:
        return existing
    csv_path = sorted(fleet_services.FIXTURE_DIR.glob("resource-*.csv"))[-1]
    csv_text = csv_path.read_text(encoding="utf-8")
    fleet = fleet_services._parse(csv_text, "fixture")
    epoch_min, epoch_max = fleet_services._epoch_range(fleet)
    return OrbitSnapshot.objects.create(
        id=SNAPSHOT_ID,
        fetched_at=epoch_max,
        source=OrbitSnapshot.SOURCE_FIXTURE,
        csv_text=csv_text,
        epoch_min=epoch_min,
        epoch_max=epoch_max,
        is_good=True,
    )


@pytest.fixture(scope="session")
def preset_payload(django_db_setup, django_db_blocker) -> dict:
    """Field values of the preset for DAY on the fixture snapshot, built once."""
    from backend.sandboxes import presets

    with django_db_blocker.unblock(), transaction.atomic():
        snap = fixture_snapshot()
        built = presets.build_preset(DAY, fleet_services.fleet_for_snapshot(snap), snap)
        payload = {
            "day": built.day,
            "anchor_at": built.anchor_at,
            "built_at": built.built_at,
            **{f: getattr(built, f) for f in _JSON_FIELDS},
        }
        transaction.set_rollback(True)
    return payload


@pytest.fixture
def preset(preset_payload):
    """The shared preset row (and its snapshot) in the test database."""
    from backend.sandboxes.models import PresetScenario

    snap = fixture_snapshot()
    row = PresetScenario.objects.filter(id=PRESET_ID).first()
    if row is None:
        row = PresetScenario.objects.create(id=PRESET_ID, snapshot=snap, **preset_payload)
    return row


@pytest.fixture
def one_worker(monkeypatch):
    """One CP-SAT worker, as in the planner tests, so solves are repeatable."""
    monkeypatch.setenv("SOLVER_WORKERS", "1")
