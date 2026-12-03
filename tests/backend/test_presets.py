from __future__ import annotations

import json
import logging
from datetime import timedelta

import pytest
from django.core.management import call_command

from backend.fleet import services as fleet_services
from backend.sandboxes import presets, serde
from backend.sandboxes.models import PresetScenario
from planner.params import PRESET_ORDER_COUNT, PRESET_SPAN_H
from tests.backend.conftest import ANCHOR, DAY, PRESET_ID, fixture_snapshot


@pytest.mark.django_db
def test_preset_is_deterministic_per_day(preset_payload):
    fleet_services.clear_fleet_cache()
    snap = fixture_snapshot()
    built = presets.build_preset(DAY, fleet_services.fleet_for_snapshot(snap), snap)
    assert built.anchor_at == ANCHOR
    assert built.snapshot_id == snap.id
    assert len(built.orders_json) == PRESET_ORDER_COUNT
    for field in ("orders_json", "opportunities_json", "diagnostics_json"):
        assert getattr(built, field) == preset_payload[field], field
    # A second call for the same day returns the stored preset; it is never rebuilt in place.
    again = presets.build_preset(DAY, fleet_services.fleet_for_snapshot(snap), snap)
    assert again.id == built.id
    assert PresetScenario.objects.count() == 1


@pytest.mark.django_db
def test_preset_json_round_trips_exactly(preset, preset_payload):
    stored = PresetScenario.objects.get(id=PRESET_ID)
    # The jsonb column returns exactly the values written (built in Python, before any write).
    for field in ("orders_json", "opportunities_json", "diagnostics_json"):
        assert getattr(stored, field) == preset_payload[field], field
    opps = serde.opportunities_from_json(stored.opportunities_json)
    diags = serde.diagnostics_from_json(stored.diagnostics_json)
    orders = serde.orders_from_json(stored.orders_json)
    assert sum(len(v) for v in opps.values()) > 1000
    assert any(p.candidate_starts for d in diags.values() for p in d.passes)
    # Through Python JSON text and back through the database column: identical values.
    assert serde.opportunities_to_json(opps) == stored.opportunities_json
    assert serde.diagnostics_to_json(diags) == stored.diagnostics_json
    assert serde.orders_to_json(orders) == stored.orders_json
    text = json.dumps(serde.opportunities_to_json(opps))
    assert serde.opportunities_from_json(json.loads(text)) == opps
    assert serde.diagnostics_from_json(json.loads(json.dumps(stored.diagnostics_json))) == diags
    assert serde.orders_from_json(json.loads(json.dumps(stored.orders_json))) == orders
    one = next(iter(opps.values()))[0]
    assert isinstance(one.los, tuple) and isinstance(one.rev, int)


@pytest.mark.django_db
def test_preset_for_prefers_newest_covering(preset):
    assert presets.preset_for(ANCHOR + timedelta(hours=1)).id == PRESET_ID
    # Next day with no preset of its own: the older one still covers now.
    assert presets.preset_for(ANCHOR + timedelta(hours=30)).id == PRESET_ID
    newer = PresetScenario.objects.create(
        day=DAY + timedelta(days=1),
        snapshot=preset.snapshot,
        anchor_at=ANCHOR + timedelta(days=1),
        orders_json=[],
        opportunities_json={},
        diagnostics_json={},
        built_at=ANCHOR,
    )
    assert presets.preset_for(ANCHOR + timedelta(hours=30)).id == newer.id
    assert presets.preset_for(ANCHOR + timedelta(hours=5)).id == PRESET_ID


@pytest.mark.django_db
def test_preset_for_builds_only_when_nothing_covers(preset, monkeypatch, caplog):
    calls = []

    def fake_build(day, fleet, snapshot):
        calls.append(day)
        return PresetScenario.objects.create(
            day=day,
            snapshot=snapshot,
            anchor_at=presets.anchor_for(day),
            orders_json=[],
            opportunities_json={},
            diagnostics_json={},
            built_at=presets.anchor_for(day),
        )

    monkeypatch.setattr(presets, "build_preset", fake_build)
    presets.preset_for(ANCHOR + timedelta(hours=PRESET_SPAN_H - 1))
    assert calls == []
    later = ANCHOR + timedelta(hours=PRESET_SPAN_H, minutes=5)
    with caplog.at_level(logging.WARNING, logger="backend.sandboxes.presets"):
        built = presets.preset_for(later)
    assert calls == [later.date()]
    assert built.day == later.date()
    assert any("building" in r.getMessage() for r in caplog.records)


@pytest.mark.django_db
def test_build_preset_command(preset, capsys):
    call_command("build_preset", "--day", DAY.isoformat())
    out = capsys.readouterr().out
    assert DAY.isoformat() in out and "already built" in out
    assert PresetScenario.objects.count() == 1
