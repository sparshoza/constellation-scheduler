from __future__ import annotations

import threading
from collections import Counter
from datetime import timedelta

import pytest
from django.db import connections

from backend.fleet import services as fleet_services
from backend.sandboxes import services
from backend.sandboxes.models import Assignment, Order, OrderEvent, Plan, Sandbox
from backend.sandboxes.services import OrderInput
from planner import explain, pipeline
from planner.model import Fleet
from planner.orbits import propagate
from planner.params import HORIZON_H, MIN_RUN_INTERVAL_S, VALUE_BY_PRIORITY
from tests.backend.conftest import ANCHOR, NOW

RUN_GAP = timedelta(seconds=MIN_RUN_INTERVAL_S)


@pytest.fixture
def runs(monkeypatch):
    """Every pipeline.plan call made by the service: (arguments, outcome)."""
    calls = []
    real_plan = pipeline.plan

    def spy(*args, **kwargs):
        out = real_plan(*args, **kwargs)
        calls.append((args, kwargs, out))
        return out

    monkeypatch.setattr(services.pipeline, "plan", spy)
    return calls


def _check_changed_reasons(sb, call) -> None:
    """Reasons set by this run hold against its input and result (spec 7.8), and the stored
    rows carry exactly the decision's reason."""
    (orders, states, opps, diags, _fleet, now_s), kwargs, out = call
    inp, w_diags = pipeline.solve_input(
        orders, states, opps, diags, now_s, kwargs.get("horizon_end_s")
    )
    rows = {o.order_id: o for o in Order.objects.filter(sandbox=sb)}
    checked = 0
    for oid, d in out.decisions.items():
        row = rows[oid]
        assert (row.status, row.opportunity_id) == (d.status, d.opportunity_id)
        assert (row.reason_code, row.reason_facts, row.reason_text) == (
            d.reason.code,
            d.reason.facts,
            d.reason.text,
        )
        if d.changed:
            assert explain.check_reason(d, inp, out.cpsat, w_diags) == []
            checked += 1
    assert checked


def _statuses(sb) -> dict[str, str]:
    return dict(Order.objects.filter(sandbox=sb).values_list("order_id", "status"))


@pytest.mark.django_db
def test_run_schedule_sets_statuses_and_events(preset, one_worker, runs):
    sb, _ = services.get_or_create_sandbox(None, NOW)
    plan = services.run_schedule(sb, NOW)
    assert plan.solver == "CPSAT" and plan.status in ("OPTIMAL", "FEASIBLE")
    assert plan.summary.startswith("CP-SAT scheduled")
    greedy = Plan.objects.get(sandbox=sb, solver="GREEDY")
    assert greedy.summary.startswith("Greedy scheduled")

    orders = list(Order.objects.filter(sandbox=sb))
    assert {o.status for o in orders} <= {"SCHEDULED", "REJECTED"}
    assert any(o.status == "SCHEDULED" for o in orders)
    assert any(o.status == "REJECTED" for o in orders)
    for o in orders:
        assert o.reason_code and o.reason_text
        assert (o.opportunity_id is not None) == (o.status == "SCHEDULED")

    placed = {a.order.order_id: a for a in Assignment.objects.filter(plan=plan)}
    assert set(placed) == {o.order_id for o in orders if o.status == "SCHEDULED"}
    for o in orders:
        if o.order_id in placed:
            assert placed[o.order_id].opportunity_id == o.opportunity_id
    assert plan.value == sum(VALUE_BY_PRIORITY[o.priority] for o in orders if o.order_id in placed)

    events = list(OrderEvent.objects.filter(order__sandbox=sb))
    assert len(events) == len(orders)
    for e in events:
        assert e.plan_id == plan.id and e.from_status == "SUBMITTED"
        assert e.to_status == e.order.status and e.reason_code == e.order.reason_code
    sb.refresh_from_db()
    assert sb.last_run_at == NOW

    assert len(runs) == 1
    _check_changed_reasons(sb, runs[0])


@pytest.mark.django_db(transaction=True)
def test_rate_limited_and_no_duplicate_events(preset, one_worker):
    sb, _ = services.get_or_create_sandbox(None, NOW)
    barrier = threading.Barrier(2, timeout=30)
    plans, limited, errors = [], [], []

    def run():
        try:
            barrier.wait()
            plans.append(services.run_schedule(sb, NOW).id)
        except services.RateLimited as err:
            limited.append(err.retry_after_seconds)
        except Exception as err:  # surfaced by the assertion below
            errors.append(err)
        finally:
            connections.close_all()

    threads = [threading.Thread(target=run) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert len(plans) == 1 and len(limited) == 1
    assert 0 < limited[0] <= MIN_RUN_INTERVAL_S
    assert Plan.objects.filter(sandbox=sb, solver="CPSAT").count() == 1
    pairs = Counter(OrderEvent.objects.filter(order__sandbox=sb).values_list("order_id", "plan_id"))
    assert pairs and max(pairs.values()) == 1
    assert len(pairs) == Order.objects.filter(sandbox=sb).count()

    # Straight after, still rate limited; after the interval a second run is accepted.
    with pytest.raises(services.RateLimited):
        services.run_schedule(sb, NOW + timedelta(seconds=1))
    services.run_schedule(sb, NOW + RUN_GAP)
    assert Plan.objects.filter(sandbox=sb, solver="CPSAT").count() == 2


@pytest.mark.django_db
def test_rejected_orders_excluded_from_next_run(preset, one_worker, runs):
    sb, _ = services.get_or_create_sandbox(None, NOW)
    first = services.run_schedule(sb, NOW)
    rejected = {
        o.order_id: (o.reason_code, o.reason_text)
        for o in Order.objects.filter(sandbox=sb, status="REJECTED")
    }
    assert rejected

    second = services.run_schedule(sb, NOW + RUN_GAP)
    states = runs[-1][0][1]
    assert all(states[oid].status == "REJECTED" for oid in rejected)
    assert all(runs[-1][2].decisions[oid].changed is False for oid in rejected)
    for o in Order.objects.filter(sandbox=sb, order_id__in=rejected):
        assert o.status == "REJECTED"
        assert (o.reason_code, o.reason_text) == rejected[o.order_id]
    assert not Assignment.objects.filter(plan=second, order__order_id__in=rejected).exists()
    assert not OrderEvent.objects.filter(plan=second, order__order_id__in=rejected).exists()
    # Nothing changed between the two runs, so the second writes no events at all.
    assert not OrderEvent.objects.filter(plan=second).exists()
    assert OrderEvent.objects.filter(plan=first).count() == Order.objects.filter(sandbox=sb).count()


@pytest.mark.django_db
def test_rush_flow_moves_something(preset, one_worker, runs):
    sb, _ = services.get_or_create_sandbox(None, NOW)
    services.run_schedule(sb, NOW)
    before = _statuses(sb)
    rush = services.add_rush_order(sb, NOW + RUN_GAP)
    assert rush.order_id == "RUSH-1" and rush.priority == 5 and rush.key.startswith("rush-")
    assert rush.status == "SUBMITTED" and not rush.from_preset
    plan = services.run_schedule(sb, NOW + RUN_GAP)
    rush.refresh_from_db()
    assert rush.status == "SCHEDULED"
    changed = OrderEvent.objects.filter(plan=plan).exclude(order=rush)
    moved_or_bumped = {e.order.order_id: e.to_status for e in changed}
    assert moved_or_bumped, "the rush order displaced nothing"
    assert set(moved_or_bumped.values()) <= {"MOVED", "REJECTED"}
    for oid in moved_or_bumped:
        assert before[oid] == "SCHEDULED"
    _check_changed_reasons(sb, runs[-1])


@pytest.mark.django_db
def test_plans_are_pruned_and_history_kept(preset, one_worker):
    sb, _ = services.get_or_create_sandbox(None, NOW)
    for k in range(4):
        services.run_schedule(sb, NOW + k * RUN_GAP)
    assert Plan.objects.filter(sandbox=sb, solver="CPSAT").count() == 2
    assert Plan.objects.filter(sandbox=sb, solver="GREEDY").count() == 1
    # The first plan's events outlive the plan itself.
    assert (
        OrderEvent.objects.filter(order__sandbox=sb).count()
        >= Order.objects.filter(sandbox=sb).count()
    )


@pytest.mark.django_db
def test_dry_run_writes_nothing(preset, one_worker):
    sb, _ = services.get_or_create_sandbox(None, NOW)
    services.run_schedule(sb, NOW)
    counts = (Order.objects.count(), Plan.objects.count(), OrderEvent.objects.count())
    data = OrderInput(
        name="What if",
        lat=34.05,
        lon=-118.24,
        window_start=NOW + timedelta(hours=2),
        window_end=NOW + timedelta(hours=40),
        priority=5,
    )
    answer = services.dry_run(sb, data, NOW)
    assert answer.verdict in ("YES", "YES_WITH_MOVES", "NO")
    assert (Order.objects.count(), Plan.objects.count(), OrderEvent.objects.count()) == counts
    with pytest.raises(services.ValidationError):
        services.dry_run(sb, OrderInput(**{**data.__dict__, "priority": 9}), NOW)


@pytest.mark.django_db
def test_capacity_and_ground_tracks(preset, one_worker):
    sb, _ = services.get_or_create_sandbox(None, NOW)
    plan = services.run_schedule(sb, NOW)
    buckets = services.capacity(sb, NOW, 6)
    sats = {b.sat_id for b in buckets}
    assert len(buckets) == len(sats) * (HORIZON_H // 6)
    assert sum(b.planned for b in buckets) == Assignment.objects.filter(plan=plan).count()

    start = NOW.timestamp()
    tracks = services.ground_tracks(["SAT-01", "SAT-02"], start, start + 600.0, 60.0)
    assert set(tracks) == {"SAT-01", "SAT-02"}
    for points in tracks.values():
        assert len(points) == 11
        for t, lat, lon in points:
            assert start <= t <= start + 600.0
            assert -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0
    with pytest.raises(ValueError):
        services.ground_tracks(["SAT-99"], start, start + 600.0, 60.0)


@pytest.mark.django_db
def test_horizon_clipped_to_preset_span(preset, one_worker):
    late = ANCHOR + timedelta(hours=60)
    sb, _ = services.get_or_create_sandbox(None, late)
    assert services.horizon_end(sb, late) == ANCHOR + timedelta(hours=96)
    plan = services.run_schedule(sb, late)
    end = (ANCHOR + timedelta(hours=96)).timestamp()
    assert all(a.end.timestamp() <= end for a in Assignment.objects.filter(plan=plan))


@pytest.mark.django_db
def test_reset_and_purge(preset, one_worker):
    sb, _ = services.get_or_create_sandbox(None, NOW)
    services.submit_order(
        sb,
        "mine",
        OrderInput(
            name="Mine",
            lat=1.3,
            lon=103.8,
            window_start=NOW + timedelta(hours=2),
            window_end=NOW + timedelta(hours=20),
            priority=2,
        ),
        NOW,
    )
    services.run_schedule(sb, NOW)
    fresh = services.reset(sb, NOW + timedelta(minutes=5))
    assert fresh.id == sb.id and fresh.last_run_at is None
    assert not Order.objects.filter(sandbox=fresh, from_preset=False).exists()
    assert not Plan.objects.filter(sandbox=fresh).exists()
    assert set(_statuses(fresh).values()) == {"SUBMITTED"}

    other, _ = services.get_or_create_sandbox(None, NOW + timedelta(hours=3))
    gone = services.purge_expired(NOW + timedelta(hours=7))
    assert gone == 1
    assert list(Sandbox.objects.values_list("id", flat=True)) == [other.id]


@pytest.mark.django_db
def test_ground_tracks_follow_the_sandbox_snapshot(preset, monkeypatch):
    sb, _ = services.get_or_create_sandbox(None, NOW)

    def newer_fleet():
        raise AssertionError("a sandbox's tracks must not use the newest snapshot")

    monkeypatch.setattr(services, "current_fleet", newer_fleet)
    start = NOW.timestamp()
    tracks = services.ground_tracks(["SAT-03"], start, start + 300.0, 60.0, sb=sb)
    fleet = fleet_services.fleet_for_snapshot(sb.preset.snapshot)
    eph = propagate(
        Fleet((fleet.by_id("SAT-03"),), fleet.epoch_s, fleet.source), start, start + 300.0, 60.0
    )
    lat, lon = services._lat_lon(eph.ecef_km[0])
    expected = [
        (float(t), float(a), float(b)) for t, a, b in zip(eph.times_s, lat, lon, strict=True)
    ]
    assert tracks["SAT-03"] == expected
