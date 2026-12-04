import ast
import importlib.util
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from backend.fleet import celestrak, services
from backend.fleet.models import FetchAttempt, OrbitSnapshot

REPO = Path(__file__).resolve().parents[2]
FIXTURE_CSV = next((REPO / "fixtures" / "orbits").glob("resource-*.csv")).read_text(
    encoding="utf-8"
)
T0 = datetime(2026, 12, 4, 6, 0, tzinfo=UTC)


class FakeHttp:
    def __init__(self, status_code, text=FIXTURE_CSV, error=""):
        self.result = celestrak.CsvFetch(status_code, text, error)
        self.calls = []

    def __call__(self, url):
        self.calls.append(url)
        return self.result


@pytest.fixture(autouse=True)
def _clear_cache():
    services.clear_fleet_cache()
    yield
    services.clear_fleet_cache()


@pytest.mark.django_db
def test_refresh_stores_good_snapshot():
    http = FakeHttp(200)
    outcome = services.refresh_orbits(T0, http_get=http)
    assert outcome == "fetched"
    assert http.calls == [celestrak.URL]
    snap = OrbitSnapshot.objects.get()
    assert snap.source == "celestrak"
    assert snap.is_good
    assert snap.source_url == celestrak.URL
    assert snap.epoch_min <= snap.epoch_max
    attempt = FetchAttempt.objects.get()
    assert attempt.status_code == 200 and not attempt.skip_next_daily
    fleet, current = services.current_fleet()
    assert current.id == snap.id
    assert len(fleet.sats) >= 30


@pytest.mark.django_db
def test_refresh_skips_within_two_hours():
    first = FakeHttp(200)
    assert services.refresh_orbits(T0, http_get=first) == "fetched"
    second = FakeHttp(200)
    assert services.refresh_orbits(T0 + timedelta(minutes=119), http_get=second) == (
        "skipped_recent"
    )
    assert second.calls == []
    assert FetchAttempt.objects.count() == 1
    third = FakeHttp(200)
    assert services.refresh_orbits(T0 + timedelta(hours=2), http_get=third) == "fetched"
    assert len(third.calls) == 1


@pytest.mark.django_db
def test_403_keeps_previous_and_backs_off():
    assert services.refresh_orbits(T0, http_get=FakeHttp(200)) == "fetched"
    previous = OrbitSnapshot.objects.get()
    day = T0 + timedelta(days=1)
    assert services.refresh_orbits(day, http_get=FakeHttp(403, text="")) == "failed"
    assert OrbitSnapshot.objects.count() == 1
    assert FetchAttempt.objects.order_by("-at").first().skip_next_daily
    skipped = FakeHttp(200)
    next_day = day + timedelta(days=1)
    assert services.refresh_orbits(next_day, http_get=skipped) == "skipped_backoff"
    assert skipped.calls == []
    assert not FetchAttempt.objects.filter(skip_next_daily=True).exists()
    after = FakeHttp(200)
    assert services.refresh_orbits(next_day + timedelta(days=1), http_get=after) == "fetched"
    assert len(after.calls) == 1
    assert OrbitSnapshot.objects.filter(id=previous.id).exists()


@pytest.mark.django_db
def test_500_backs_off():
    assert services.refresh_orbits(T0, http_get=FakeHttp(503, text="")) == "failed"
    assert OrbitSnapshot.objects.count() == 0
    assert FetchAttempt.objects.get().skip_next_daily
    http = FakeHttp(200)
    later = T0 + timedelta(days=1)
    assert services.refresh_orbits(later, http_get=http) == "skipped_backoff"
    assert http.calls == []


@pytest.mark.django_db
def test_other_failures_do_not_back_off():
    assert services.refresh_orbits(T0, http_get=FakeHttp(404, text="")) == "failed"
    assert not FetchAttempt.objects.get().skip_next_daily
    net = FakeHttp(None, text="", error="timed out")
    assert services.refresh_orbits(T0 + timedelta(hours=3), http_get=net) == "failed"
    latest = FetchAttempt.objects.order_by("-at").first()
    assert latest.status_code is None and latest.error == "timed out"
    assert not latest.skip_next_daily
    bad = FakeHttp(200, text="not,a,csv\n1,2,3\n")
    assert services.refresh_orbits(T0 + timedelta(hours=6), http_get=bad) == "failed"
    assert OrbitSnapshot.objects.count() == 0


@pytest.mark.django_db
def test_current_fleet_falls_back_to_fixture():
    assert OrbitSnapshot.objects.count() == 0
    fleet, snap = services.current_fleet()
    assert snap.source == "fixture" and snap.is_good
    assert OrbitSnapshot.objects.count() == 1
    assert fleet.sats[0].sat_id == "SAT-01"
    again, snap_again = services.current_fleet()
    assert again is fleet and snap_again.id == snap.id
    assert OrbitSnapshot.objects.count() == 1


@pytest.mark.django_db
def test_current_fleet_prefers_newest_good_snapshot():
    _, fixture = services.current_fleet()
    assert services.refresh_orbits(T0, http_get=FakeHttp(200)) == "fetched"
    _, snap = services.current_fleet()
    assert snap.source == "celestrak" and snap.id != fixture.id


@pytest.mark.django_db
def test_load_orbit_fixture_is_idempotent(capsys):
    from django.core.management import call_command

    call_command("load_orbit_fixture")
    call_command("load_orbit_fixture")
    assert OrbitSnapshot.objects.filter(source="fixture").count() == 1


@pytest.mark.django_db
def test_refresh_command_prints_no_names(capsys, monkeypatch):
    from django.core.management import call_command

    monkeypatch.setattr(celestrak, "urllib_get", FakeHttp(200))
    call_command("refresh_orbits")
    out = capsys.readouterr().out
    assert "fetched" in out
    assert "SCD 1" not in out


def test_never_called_from_request_path():
    modules = [
        "backend.fleet.services",
        "backend.gql",
        "backend.gql.schema",
        "backend.sandboxes.services",
    ]
    present = []
    for name in modules:
        try:
            if importlib.util.find_spec(name) is not None:
                present.append(name)
        except ModuleNotFoundError:
            continue
    code = (
        "import sys, django\n"
        "django.setup()\n"
        f"import importlib\n[importlib.import_module(m) for m in {present!r}]\n"
        "assert 'backend.fleet.celestrak' not in sys.modules, 'celestrak loaded'\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=REPO,
        capture_output=True,
        text=True,
        env={
            **__import__("os").environ,
            "DJANGO_SETTINGS_MODULE": "backend.settings",
            "PYTHONPATH": str(REPO),
        },
    )
    assert result.returncode == 0, result.stderr

    allowed = {
        REPO / "backend" / "fleet" / "services.py",
        *(REPO / "backend" / "fleet" / "management" / "commands").glob("*.py"),
    }
    offenders = []
    for path in (REPO / "backend").rglob("*.py"):
        if path in allowed or path.name == "celestrak.py":
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                hit = any(a.name.endswith("celestrak") for a in node.names)
            elif isinstance(node, ast.ImportFrom):
                hit = (node.module or "").endswith("celestrak") or any(
                    a.name == "celestrak" for a in node.names
                )
            else:
                continue
            if hit:
                offenders.append(str(path.relative_to(REPO)))
    assert offenders == []


def test_ephemeris_cache_survives_concurrent_fills(monkeypatch):
    # Many threads fill and evict the two-entry cache at once; without a lock two of them can
    # evict the same key and one raises KeyError.
    import threading
    import time
    from types import SimpleNamespace

    monkeypatch.setattr(services, "fleet_for_snapshot", lambda snap: None)

    def slow_propagate(*args):
        time.sleep(0.01)
        return object()

    class SlowDict(dict):
        # Widens the gap between choosing the oldest key and evicting it.
        def __iter__(self):
            keys = list(super().__iter__())
            time.sleep(0.005)
            return iter(keys)

    monkeypatch.setattr(services, "propagate", slow_propagate)
    monkeypatch.setattr(services, "_ephemeris_cache", SlowDict())
    errors = []
    barrier = threading.Barrier(16)

    def fill(k):
        try:
            barrier.wait()
            for j in range(20):
                services.preset_ephemeris(SimpleNamespace(id=1), float((k + j) % 6))
        except Exception as err:
            errors.append(err)

    threads = [threading.Thread(target=fill, args=(k,)) for k in range(16)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert len(services._ephemeris_cache) <= services.MAX_CACHED_EPHEMERIDES
