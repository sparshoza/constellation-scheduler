"""The daily cron endpoint: refresh orbits, build today's preset, purge expired sandboxes.

GET /api/cron/daily with `Authorization: Bearer <CRON_SECRET>`. This is the only web path that
may download CelesTrak data (and only through the policy guard in refresh_orbits). A failed or
skipped refresh never stops the preset build or the purge: the newest good snapshot stays in
use and the outcome is reported in the response.
"""

from __future__ import annotations

import hmac
import logging
import time
from datetime import UTC, datetime

from django.conf import settings
from django.http import HttpRequest, JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_GET

from backend.fleet import services as fleet_services
from backend.sandboxes import presets, services
from backend.sandboxes.models import PresetScenario

log = logging.getLogger(__name__)

BEARER = "Bearer "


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


def _failure(step: str, orbits: str, started: float) -> JsonResponse:
    return JsonResponse(
        {
            "error": f"{step} step failed",
            "step": step,
            "orbits": orbits,
            "elapsed_s": round(time.monotonic() - started, 3),
        },
        status=500,
    )


@require_GET
def daily(request: HttpRequest) -> JsonResponse:
    if not _authorized(request):
        return JsonResponse({"error": "unauthorized"}, status=401)
    started = time.monotonic()
    now = utcnow()
    day = now.astimezone(UTC).date()

    try:
        orbits = fleet_services.refresh_orbits(now)
    except Exception as err:  # any refresh error leaves the last good snapshot in use
        log.error("cron: orbit refresh raised %s", type(err).__name__)
        orbits = "failed"
    log.info("cron: orbits %s", orbits)

    try:
        if not PresetScenario.objects.filter(day=day).exists():
            fleet, snapshot = fleet_services.current_fleet()
            presets.build_preset(day, fleet, snapshot)
    except Exception as err:
        log.error("cron: preset step failed (%s)", type(err).__name__)
        return _failure("preset", orbits, started)
    log.info("cron: preset %s ready", day.isoformat())

    try:
        purged = services.purge_expired(now)
    except Exception as err:
        log.error("cron: purge step failed (%s)", type(err).__name__)
        return _failure("purge", orbits, started)
    log.info("cron: purged %d sandboxes", purged)

    return JsonResponse(
        {
            "orbits": orbits,
            "preset_day": day.isoformat(),
            "purged": purged,
            "elapsed_s": float(round(time.monotonic() - started, 3)),
        }
    )
