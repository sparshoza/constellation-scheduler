from __future__ import annotations

import logging
from datetime import timedelta

import pytest
from django.test import Client

from backend.fleet import celestrak
from backend.fleet import services as fleet_services
from backend.fleet.models import FetchAttempt, OrbitSnapshot
from backend.sandboxes import cron, presets
from backend.sandboxes.models import PresetScenario, Sandbox
from tests.backend.conftest import DAY, NOW
from tests.backend.test_fleet import FIXTURE_CSV, FakeHttp

URL = "/api/cron/daily"
SECRET = "test-cron-secret"
KEYS = {"orbits", "preset_day", "purged", "pruned", "elapsed_s"}


@pytest.fixture(autouse=True)
def _cron_env(settings, monkeypatch):
    settings.CRON_SECRET = SECRET
    monkeypatch.setattr(cron, "utcnow", lambda: NOW)
    fleet_services.clear_fleet_cache()
    yield
    fleet_services.clear_fleet_cache()


def _get(secret: str | None = SECRET, **extra):
    headers = {} if secret is None else {"HTTP_AUTHORIZATION": f"Bearer {secret}"}
    return Client().get(URL, **headers, **extra)


def _fake_http(monkeypatch, status=200) -> FakeHttp:
    http = FakeHttp(status, text=FIXTURE_CSV if status == 200 else "")
    monkeypatch.setattr(celestrak, "urllib_get", http)
    return http


def _expired_sandbox(preset) -> Sandbox:
    return Sandbox.objects.create(
        preset=preset,
        created_at=NOW - timedelta(hours=9),
        last_used_at=NOW - timedelta(hours=8),
        expires_at=NOW - timedelta(hours=2),
    )


@pytest.mark.django_db
def test_cron_requires_secret(settings, monkeypatch):
    http = _fake_http(monkeypatch)
    # Missing header and wrong secrets.
    assert _get(None).status_code == 401
    assert _get("wrong-secret").status_code == 401
    assert Client().get(URL, HTTP_AUTHORIZATION=SECRET).status_code == 401  # no Bearer scheme
    assert Client().get(URL, HTTP_AUTHORIZATION="Basic " + SECRET).status_code == 401
    # An empty configured secret never authenticates, not even an empty bearer token.
    for configured in ("", None):
        settings.CRON_SECRET = configured
        assert _get(SECRET).status_code == 401
        assert _get("").status_code == 401
        assert _get(None).status_code == 401
    assert http.calls == []  # nothing ran
    assert FetchAttempt.objects.count() == 0
    resp = _get("wrong-secret")
    assert SECRET.encode() not in resp.content


@pytest.mark.django_db
def test_cron_allows_only_get(monkeypatch):
    http = _fake_http(monkeypatch)
    for method in ("post", "put", "delete", "patch"):
        resp = getattr(Client(), method)(URL, HTTP_AUTHORIZATION=f"Bearer {SECRET}")
        assert resp.status_code == 405, method
    assert http.calls == []


@pytest.mark.django_db
def test_cron_runs_all_three(preset, monkeypatch):
    http = _fake_http(monkeypatch)
    expired = _expired_sandbox(preset)
    live = Sandbox.objects.create(
        preset=preset, created_at=NOW, last_used_at=NOW, expires_at=NOW + timedelta(hours=3)
    )
    built = []

    def fake_build(day, fleet, snapshot):
        built.append((day, snapshot.id))
        return PresetScenario.objects.create(
            day=day,
            snapshot=snapshot,
            anchor_at=preset.anchor_at,
            built_at=NOW,
            orders_json=preset.orders_json,
            opportunities_json=preset.opportunities_json,
            diagnostics_json=preset.diagnostics_json,
        )

    # Today's preset is missing, so the cron builds it (the shared row is for the previous day).
    PresetScenario.objects.filter(pk=preset.pk).update(day=DAY - timedelta(days=1))
    monkeypatch.setattr(presets, "build_preset", fake_build)

    resp = _get()

    assert resp.status_code == 200
    body = resp.json()
    assert set(body) == KEYS
    assert body["orbits"] == "fetched"
    assert body["preset_day"] == DAY.isoformat()
    assert body["purged"] == 1
    assert isinstance(body["elapsed_s"], float) and body["elapsed_s"] >= 0
    # 1. one fetch, one new good snapshot.
    assert len(http.calls) == 1
    new_snapshot = OrbitSnapshot.objects.exclude(source=OrbitSnapshot.SOURCE_FIXTURE).get()
    # 2. today's preset built from that newest snapshot.
    assert built == [(DAY, new_snapshot.id)]
    assert PresetScenario.objects.filter(day=DAY).exists()
    # 3. expired sandboxes purged, live ones kept.
    assert not Sandbox.objects.filter(pk=expired.pk).exists()
    assert Sandbox.objects.filter(pk=live.pk).exists()


@pytest.mark.django_db
def test_cron_reuses_todays_preset(preset, monkeypatch):
    _fake_http(monkeypatch)

    def no_build(*args, **kwargs):
        raise AssertionError("preset must not be rebuilt")

    monkeypatch.setattr(presets, "build_preset", no_build)
    resp = _get()
    assert resp.status_code == 200
    assert resp.json()["preset_day"] == DAY.isoformat()
    assert PresetScenario.objects.count() == 1


@pytest.mark.django_db
@pytest.mark.parametrize("status", [403, 503, 404])
def test_failed_refresh_still_builds_preset_and_purges(preset, monkeypatch, status):
    _fake_http(monkeypatch, status)
    PresetScenario.objects.filter(pk=preset.pk).update(day=DAY - timedelta(days=1))
    expired = _expired_sandbox(preset)
    built = []

    def fake_build(day, fleet, snapshot):
        built.append(snapshot.source)
        return PresetScenario.objects.create(
            day=day,
            snapshot=snapshot,
            anchor_at=preset.anchor_at,
            built_at=NOW,
            orders_json=preset.orders_json,
            opportunities_json=preset.opportunities_json,
            diagnostics_json=preset.diagnostics_json,
        )

    monkeypatch.setattr(presets, "build_preset", fake_build)
    resp = _get()
    assert resp.status_code == 200
    body = resp.json()
    assert set(body) == KEYS
    assert body["orbits"] == "failed"
    assert body["purged"] == 1
    assert body["preset_day"] == DAY.isoformat()
    assert built == [OrbitSnapshot.SOURCE_FIXTURE]  # the last good snapshot is kept
    assert not Sandbox.objects.filter(pk=expired.pk).exists()


@pytest.mark.django_db
def test_skipped_refresh_is_reported_and_does_not_stop(preset, monkeypatch):
    http = _fake_http(monkeypatch)
    FetchAttempt.objects.create(at=NOW - timedelta(minutes=30), status_code=200)
    body = _get().json()
    assert body["orbits"] == "skipped_recent"
    assert http.calls == []
    assert body["preset_day"] == DAY.isoformat()


@pytest.mark.django_db
def test_preset_failure_returns_500_naming_the_step(preset, monkeypatch, caplog):
    _fake_http(monkeypatch)
    PresetScenario.objects.filter(pk=preset.pk).update(day=DAY - timedelta(days=1))
    expired = _expired_sandbox(preset)

    def boom(*args, **kwargs):
        raise RuntimeError("SAT-07 exploded")

    monkeypatch.setattr(presets, "build_preset", boom)
    with caplog.at_level(logging.INFO):
        resp = _get()
    assert resp.status_code == 500
    body = resp.json()
    assert body["step"] == "preset"
    assert body["orbits"] == "fetched"
    assert SECRET not in resp.content.decode()
    assert "SAT-07" not in resp.content.decode()
    assert "SAT-07" not in caplog.text and SECRET not in caplog.text
    assert any("preset" in r.getMessage() for r in caplog.records)
    # The other steps still ran.
    assert body["failed"] == ["preset"]
    assert body["purged"] == 1
    assert not Sandbox.objects.filter(pk=expired.pk).exists()


@pytest.mark.django_db
def test_purge_failure_returns_500_naming_the_step(preset, monkeypatch):
    _fake_http(monkeypatch)

    def boom(now):
        raise RuntimeError("db down")

    monkeypatch.setattr(cron.services, "purge_expired", boom)
    resp = _get()
    assert resp.status_code == 500
    assert resp.json()["step"] == "purge"
    assert resp.json()["failed"] == ["purge"]
    assert resp.json()["pruned"]["fetch_attempts"] >= 0  # pruning still ran


# Storage pruning ------------------------------------------------------------------------------


def _copy_preset(preset, day, anchor, snapshot=None) -> PresetScenario:
    return PresetScenario.objects.create(
        day=day,
        snapshot=snapshot or preset.snapshot,
        anchor_at=anchor,
        built_at=anchor,
        orders_json=[],
        opportunities_json={},
        diagnostics_json={},
    )


def _snapshot(fetched_at, good=True) -> OrbitSnapshot:
    return OrbitSnapshot.objects.create(
        fetched_at=fetched_at,
        source=OrbitSnapshot.SOURCE_CELESTRAK,
        csv_text="x",
        epoch_min=fetched_at,
        epoch_max=fetched_at,
        is_good=good,
    )


@pytest.mark.django_db
def test_prune_presets_keeps_live_and_covering_ones(preset):
    anchor = preset.anchor_at  # covers NOW (anchor + 6 h)
    old_free = _copy_preset(preset, DAY - timedelta(days=9), anchor - timedelta(days=9))
    old_used = _copy_preset(preset, DAY - timedelta(days=8), anchor - timedelta(days=8))
    recent = _copy_preset(preset, DAY - timedelta(days=2), anchor - timedelta(days=2))
    Sandbox.objects.create(
        preset=old_used, created_at=NOW, last_used_at=NOW, expires_at=NOW + timedelta(hours=1)
    )
    assert cron.prune_presets(NOW) == 1
    kept = set(PresetScenario.objects.values_list("pk", flat=True))
    assert kept == {preset.pk, old_used.pk, recent.pk}  # recent still covers NOW
    assert old_free.pk not in kept


@pytest.mark.django_db
def test_prune_snapshots_keeps_referenced_newest_good_and_fixture(preset):
    fixture = preset.snapshot
    unused_old = _snapshot(NOW - timedelta(days=5))
    used = _snapshot(NOW - timedelta(days=4))
    newest_good = _snapshot(NOW - timedelta(hours=2))  # newer than the fixture's epoch
    bad_new = _snapshot(NOW - timedelta(hours=1), good=False)
    _copy_preset(preset, DAY - timedelta(days=1), preset.anchor_at - timedelta(days=1), used)
    assert cron.prune_snapshots() == 2
    kept = set(OrbitSnapshot.objects.values_list("pk", flat=True))
    assert kept == {fixture.pk, used.pk, newest_good.pk}
    assert unused_old.pk not in kept and bad_new.pk not in kept


@pytest.mark.django_db
def test_prune_fetch_attempts_keeps_recent_and_the_latest():
    old = [FetchAttempt.objects.create(at=NOW - timedelta(days=d)) for d in (60, 45)]
    recent = FetchAttempt.objects.create(at=NOW - timedelta(days=3))
    assert cron.prune_fetch_attempts(NOW) == 2
    assert list(FetchAttempt.objects.values_list("pk", flat=True)) == [recent.pk]
    assert not FetchAttempt.objects.filter(pk__in=[a.pk for a in old]).exists()
    # The newest row carries the 2 h guard and the backoff flag, so it is never deleted.
    FetchAttempt.objects.all().delete()
    latest = FetchAttempt.objects.create(at=NOW - timedelta(days=90), skip_next_daily=True)
    assert cron.prune_fetch_attempts(NOW) == 0
    assert FetchAttempt.objects.filter(pk=latest.pk).exists()


@pytest.mark.django_db
def test_cron_prunes_after_the_purge(preset, monkeypatch):
    _fake_http(monkeypatch)
    _expired_sandbox(preset)
    stale = _copy_preset(preset, DAY - timedelta(days=9), preset.anchor_at - timedelta(days=9))
    body = _get().json()
    assert body["purged"] == 1
    assert body["pruned"]["presets"] == 1
    assert not PresetScenario.objects.filter(pk=stale.pk).exists()


@pytest.mark.django_db
def test_one_failed_prune_step_does_not_skip_the_others(preset, monkeypatch):
    _fake_http(monkeypatch)
    FetchAttempt.objects.create(at=NOW - timedelta(days=60))

    def boom(*args):
        raise RuntimeError("db down")

    monkeypatch.setattr(cron, "prune_presets", boom)
    resp = _get()
    assert resp.status_code == 500
    body = resp.json()
    assert body["failed"] == ["prune_presets"]
    assert body["pruned"]["fetch_attempts"] >= 1
