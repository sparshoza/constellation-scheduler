from __future__ import annotations

import math
import threading
import uuid
from dataclasses import replace
from datetime import timedelta

import pytest
from django.db import connections

from backend.sandboxes import services
from backend.sandboxes.models import Order, Sandbox
from backend.sandboxes.services import OrderInput
from planner.params import FROZEN_WINDOW_S, SANDBOX_TTL_H
from tests.backend.conftest import NOW, PRESET_ID


def _input(**changes) -> OrderInput:
    base = OrderInput(
        name="Harbour check",
        lat=34.0,
        lon=-118.2,
        window_start=NOW + timedelta(hours=2),
        window_end=NOW + timedelta(hours=26),
        priority=3,
    )
    return replace(base, **changes)


@pytest.mark.django_db
def test_seed_drops_past_orders_and_clips(preset):
    now = NOW + timedelta(hours=24)
    sb, created = services.get_or_create_sandbox(None, now)
    assert created and sb.preset_id == PRESET_ID
    rows = list(Order.objects.filter(sandbox=sb))
    preset_orders = preset.orders_json
    expected = [o for o in preset_orders if o["window_end_s"] > now.timestamp() + FROZEN_WINDOW_S]
    assert 0 < len(rows) == len(expected) < len(preset_orders)
    by_id = {o["id"]: o for o in expected}
    for row in rows:
        src = by_id[row.order_id]
        assert row.from_preset and row.status == "SUBMITTED"
        assert row.opportunities_json is None and row.diagnostics_json is None
        assert row.window_start >= now
        assert row.window_start.timestamp() == pytest.approx(
            max(src["window_start_s"], now.timestamp()), abs=1e-5
        )
        assert row.window_end.timestamp() > now.timestamp() + FROZEN_WINDOW_S
    assert sb.expires_at == now + timedelta(hours=SANDBOX_TTL_H)


@pytest.mark.django_db
def test_expired_id_gets_new_sandbox(preset):
    sb, _ = services.get_or_create_sandbox(None, NOW)
    same, created = services.get_or_create_sandbox(str(sb.id), NOW + timedelta(hours=5))
    assert not created and same.id == sb.id
    assert same.expires_at == NOW + timedelta(hours=5 + SANDBOX_TTL_H)
    later = NOW + timedelta(hours=5 + SANDBOX_TTL_H, minutes=1)
    fresh, created = services.get_or_create_sandbox(str(sb.id), later)
    assert created and fresh.id != sb.id
    assert Order.objects.filter(sandbox=fresh).exists()
    for bad in ("not-a-uuid", "", str(uuid.uuid4())):
        other, created = services.get_or_create_sandbox(bad, later)
        assert created and other.id != fresh.id


@pytest.mark.django_db
def test_live_cap_purges_lru(preset, monkeypatch):
    monkeypatch.setattr(services, "MAX_LIVE_SANDBOXES", 3)
    made = [services.get_or_create_sandbox(None, NOW + timedelta(minutes=k))[0] for k in range(3)]
    # Touch the oldest so the second one becomes the least recently used.
    services.get_or_create_sandbox(str(made[0].id), NOW + timedelta(minutes=10))
    newest, _ = services.get_or_create_sandbox(None, NOW + timedelta(minutes=11))
    live = set(Sandbox.objects.values_list("id", flat=True))
    assert live == {made[0].id, made[2].id, newest.id}
    assert not Order.objects.filter(sandbox_id=made[1].id).exists()


@pytest.mark.django_db
def test_same_key_same_payload_returns_same_order(preset):
    sb, _ = services.get_or_create_sandbox(None, NOW)
    first = services.submit_order(sb, "key-1", _input(), NOW)
    assert first.order_id == "ORD-0201" and not first.from_preset
    assert first.status == "SUBMITTED"
    assert first.opportunities_json is not None and first.diagnostics_json is not None
    # A replay later, even after the window has passed, returns the stored order.
    again = services.submit_order(sb, "key-1", _input(), NOW + timedelta(days=2))
    assert again.pk == first.pk
    assert Order.objects.filter(sandbox=sb, key="key-1").count() == 1
    second = services.submit_order(sb, "key-2", _input(name="Second"), NOW)
    assert second.order_id == "ORD-0202"


@pytest.mark.django_db
def test_same_key_different_payload_conflicts(preset):
    sb, _ = services.get_or_create_sandbox(None, NOW)
    services.submit_order(sb, "key-1", _input(), NOW)
    for change in ({"priority": 4}, {"lat": 34.0001}, {"name": "Other"}, {"max_off_nadir": 25.0}):
        with pytest.raises(services.IdempotencyConflict):
            services.submit_order(sb, "key-1", _input(**change), NOW)
    assert Order.objects.filter(sandbox=sb, from_preset=False).count() == 1


@pytest.mark.django_db(transaction=True)
def test_concurrent_same_key_single_row(preset, monkeypatch):
    sb, _ = services.get_or_create_sandbox(None, NOW)
    barrier = threading.Barrier(2, timeout=30)
    real_access = services.order_access

    def access_then_wait(*args, **kwargs):
        out = real_access(*args, **kwargs)
        barrier.wait()  # both threads have passed the key lookup before either inserts
        return out

    monkeypatch.setattr(services, "order_access", access_then_wait)
    results, errors = [], []

    def submit():
        try:
            results.append(services.submit_order(sb, "same-key", _input(), NOW).pk)
        except Exception as err:  # surfaced by the assertion below
            errors.append(err)
        finally:
            connections.close_all()

    threads = [threading.Thread(target=submit) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert len(results) == 2 and results[0] == results[1]
    assert Order.objects.filter(sandbox=sb, key="same-key").count() == 1
    assert Order.objects.filter(sandbox=sb, from_preset=False).count() == 1


@pytest.mark.django_db
def test_validation_errors(preset):
    sb, _ = services.get_or_create_sandbox(None, NOW)
    before = Order.objects.filter(sandbox=sb).count()
    horizon_end = NOW + timedelta(hours=72)
    cases = [
        ({"window_end": NOW + timedelta(hours=2)}, "window_end"),
        ({"window_end": NOW + timedelta(hours=1)}, "window_end"),
        (
            {"window_start": NOW - timedelta(hours=5), "window_end": NOW - timedelta(hours=1)},
            "window_end",
        ),
        ({"window_start": NOW - timedelta(hours=5), "window_end": NOW}, "window_end"),
        (
            {"window_start": horizon_end, "window_end": horizon_end + timedelta(hours=3)},
            "window_start",
        ),
        ({"lat": 90.5}, "lat"),
        ({"lat": -91.0}, "lat"),
        ({"lat": math.nan}, "lat"),
        ({"lon": 180.01}, "lon"),
        ({"lon": -181.0}, "lon"),
        ({"lon": math.inf}, "lon"),
        ({"max_off_nadir": 0.0}, "max_off_nadir"),
        ({"max_off_nadir": 60.5}, "max_off_nadir"),
        ({"max_off_nadir": -5.0}, "max_off_nadir"),
        ({"priority": 0}, "priority"),
        ({"priority": 6}, "priority"),
        ({"name": "  "}, "name"),
    ]
    for k, (change, field) in enumerate(cases):
        with pytest.raises(services.ValidationError) as info:
            services.submit_order(sb, f"bad-{k}", _input(**change), NOW)
        assert info.value.field == field, (change, info.value)
        assert info.value.message
    assert Order.objects.filter(sandbox=sb).count() == before
    # The edges themselves are valid.
    ok = _input(lat=90.0, lon=-180.0, max_off_nadir=60.0, priority=5)
    services.submit_order(sb, "edge", ok, NOW)
    assert Order.objects.filter(sandbox=sb).count() == before + 1


@pytest.mark.django_db
def test_sandbox_full(preset, monkeypatch):
    sb, _ = services.get_or_create_sandbox(None, NOW)
    count = Order.objects.filter(sandbox=sb).count()
    monkeypatch.setattr(services, "MAX_ORDERS_PER_SANDBOX", count + 1)
    services.submit_order(sb, "last", _input(), NOW)
    with pytest.raises(services.SandboxFull):
        services.submit_order(sb, "one-more", _input(name="More"), NOW)
    # A replay of an accepted key still answers.
    assert services.submit_order(sb, "last", _input(), NOW).order_id == "ORD-0201"


@pytest.mark.django_db
def test_window_must_end_by_the_plan_horizon(preset):
    sb, _ = services.get_or_create_sandbox(None, NOW)
    horizon_end = NOW + timedelta(hours=72)
    late = _input(window_end=horizon_end + timedelta(seconds=1))
    with pytest.raises(services.ValidationError) as info:
        services.submit_order(sb, "late", late, NOW)
    assert info.value.field == "window_end"
    assert info.value.message == (
        "The window must end by Mon 7 Dec 06:00 UTC, the end of the plan horizon."
    )
    with pytest.raises(services.ValidationError):
        services.dry_run(sb, late, NOW)
    services.submit_order(sb, "edge", _input(window_end=horizon_end), NOW)


@pytest.mark.django_db
def test_window_end_check_uses_the_clipped_horizon(preset):
    # 30 h after the anchor the horizon is clipped to the preset span end (anchor + 96 h).
    later = NOW + timedelta(hours=24)
    sb, _ = services.get_or_create_sandbox(None, later)
    span_end = preset.anchor_at + timedelta(hours=96)
    assert services.horizon_end(sb, later) == span_end
    data = _input(
        window_start=later + timedelta(hours=2), window_end=span_end + timedelta(minutes=1)
    )
    with pytest.raises(services.ValidationError) as info:
        services.submit_order(sb, "past-span", data, later)
    assert info.value.field == "window_end"
    assert "Tue 8 Dec 00:00 UTC" in info.value.message


@pytest.mark.django_db
def test_placed_order_with_an_unknown_slot_raises_a_clear_error(preset):
    sb, _ = services.get_or_create_sandbox(None, NOW)
    row = Order.objects.filter(sandbox=sb).first()
    row.status, row.opportunity_id = "SCHEDULED", "ORD-0001:SAT-99:0"
    row.save()
    with pytest.raises(ValueError, match=f"{row.order_id}.*ORD-0001:SAT-99:0"):
        services.capacity(sb, NOW)
