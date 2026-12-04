"""The daily cron endpoint: refresh orbits, build today's preset, purge expired sandboxes and
prune storage (old presets, unused orbit snapshots, old fetch attempts).

GET /api/cron/daily with `Authorization: Bearer <CRON_SECRET>`. This is the only web path that
may download CelesTrak data (and only through the policy guard in refresh_orbits). A failed or
skipped refresh never stops the preset build or the purge: the newest good snapshot stays in
use and the outcome is reported in the response. Every later step runs in its own try, so one
failure never skips the others; any failure makes the response a 500 naming the failed steps.
"""

from __future__ import annotations

import hmac
import logging
import time
from datetime import UTC, datetime, timedelta

from django.conf import settings
from django.http import HttpRequest, JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_GET

from backend.fleet import services as fleet_services
from backend.fleet.models import FetchAttempt, OrbitSnapshot
from backend.sandboxes import presets, services
from backend.sandboxes.models import PresetScenario, Sandbox
from planner.params import PRESET_SPAN_H

log = logging.getLogger(__name__)

BEARER = "Bearer "
# Fetch attempts are kept this long (the 2 h guard needs only the newest).
FETCH_ATTEMPTS_KEPT = timedelta(days=30)


def utcnow() -> datetime:
    """The cron clock. Tests patch this to fix the time."""
    return timezone.now()


def _authorized(request: HttpRequest) -> bool:
    """True when the bearer token equals the configured secret. An empty secret never matches."""
    secret = settings.CRON_SECRET
    if not secret:
        return False
    header = request.headers.get("Authorization", "")
    if not header.startswith(BEARER):
        return False
    return hmac.compare_digest(header[len(BEARER) :].encode(), secret.encode())


def prune_presets(now: datetime) -> int:
    """Delete presets whose span has ended and that no sandbox uses; returns how many. A preset
    whose span still covers now is kept: preset_for falls back to it."""
    span = timedelta(hours=PRESET_SPAN_H)
    stale = PresetScenario.objects.filter(anchor_at__lte=now - span).exclude(
        pk__in=Sandbox.objects.values("preset_id")
    )
    _total, per_model = stale.delete()
    return per_model.get(PresetScenario._meta.label, 0)


def prune_snapshots() -> int:
    """Delete orbit snapshots no preset uses (sandboxes reach snapshots only through their
    preset), keeping the newest good one and the fixture; returns how many."""
    newest = (
        OrbitSnapshot.objects.filter(is_good=True)
        .order_by("-fetched_at", "-id")
        .values_list("pk", flat=True)
        .first()
    )
    unused = (
        OrbitSnapshot.objects.exclude(pk__in=PresetScenario.objects.values("snapshot_id"))
        .exclude(source=OrbitSnapshot.SOURCE_FIXTURE)
        .exclude(pk=newest)
    )
    _total, per_model = unused.delete()
    return per_model.get(OrbitSnapshot._meta.label, 0)


def prune_fetch_attempts(now: datetime) -> int:
    """Delete fetch attempts older than FETCH_ATTEMPTS_KEPT, never the newest one (it holds the
    2 h guard and the backoff flag); returns how many."""
    latest = FetchAttempt.objects.order_by("-at", "-id").values_list("pk", flat=True).first()
    old = FetchAttempt.objects.filter(at__lt=now - FETCH_ATTEMPTS_KEPT).exclude(pk=latest)
    _total, per_model = old.delete()
    return per_model.get(FetchAttempt._meta.label, 0)


def _step(name: str, failed: list[str], fn):
    """Run one cron step; on any error log its type, note the step and return None."""
    try:
        return fn()
    except Exception as err:  # one failed step never skips the others
        log.error("cron: %s step failed (%s)", name, type(err).__name__)
        failed.append(name)
        return None


@require_GET
def daily(request: HttpRequest) -> JsonResponse:
    if not _authorized(request):
        return JsonResponse({"error": "unauthorized"}, status=401)
    started = time.monotonic()
    now = utcnow()
    day = now.astimezone(UTC).date()
    failed: list[str] = []

    try:
        orbits = fleet_services.refresh_orbits(now)
    except Exception as err:  # any refresh error leaves the last good snapshot in use
        log.error("cron: orbit refresh raised %s", type(err).__name__)
        orbits = "failed"
    log.info("cron: orbits %s", orbits)

    def build() -> None:
        if not PresetScenario.objects.filter(day=day).exists():
            fleet, snapshot = fleet_services.current_fleet()
            presets.build_preset(day, fleet, snapshot)

    if _step("preset", failed, build) is None and "preset" not in failed:
        log.info("cron: preset %s ready", day.isoformat())
    purged = _step("purge", failed, lambda: services.purge_expired(now))
    if purged is not None:
        log.info("cron: purged %d sandboxes", purged)
    # Prune in dependency order: presets first frees their snapshots.
    pruned = {
        "presets": _step("prune_presets", failed, lambda: prune_presets(now)),
        "snapshots": _step("prune_snapshots", failed, prune_snapshots),
        "fetch_attempts": _step("prune_fetch_attempts", failed, lambda: prune_fetch_attempts(now)),
    }
    log.info("cron: pruned %s", pruned)

    body = {
        "orbits": orbits,
        "preset_day": day.isoformat(),
        "purged": purged,
        "pruned": pruned,
        "elapsed_s": float(round(time.monotonic() - started, 3)),
    }
    if failed:
        body = {"error": f"{failed[0]} step failed", "step": failed[0], "failed": failed, **body}
        return JsonResponse(body, status=500)
    return JsonResponse(body)
