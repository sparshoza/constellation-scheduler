"""The daily preset scenario: synthetic orders and their access over a 96-hour span.

The daily cron (and the build_preset command) builds today's preset. A request only builds one
when no stored preset covers now, under a database advisory lock so concurrent requests build
it once.
"""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime, timedelta

from django.db import IntegrityError, connection, transaction

from backend.fleet.models import OrbitSnapshot
from backend.fleet.services import current_fleet, preset_ephemeris
from backend.sandboxes import serde
from backend.sandboxes.models import PresetScenario
from planner.access import access_for_orders
from planner.model import Fleet
from planner.params import PRESET_SPAN_H
from planner.scenario import preset_orders

log = logging.getLogger(__name__)

SPAN = timedelta(hours=PRESET_SPAN_H)
JSON_FIELDS = ("orders_json", "opportunities_json", "diagnostics_json")
# pg_advisory_xact_lock key for building a preset inside a request.
BUILD_LOCK_KEY = 7_202_612_030


def anchor_for(day: date) -> datetime:
    """00:00 UTC of day."""
    return datetime(day.year, day.month, day.day, tzinfo=UTC)


def span_end(preset: PresetScenario) -> datetime:
    return preset.anchor_at + SPAN


def build_preset(day: date, fleet: Fleet, snapshot: OrbitSnapshot) -> PresetScenario:
    """The preset for day on snapshot (fleet is that snapshot's fleet), built if missing.

    Deterministic: the same day and snapshot give the same orders, opportunities and ids. A
    stored preset for the day is returned as it is, never rebuilt, because sandboxes hold its
    opportunity ids.
    """
    existing = PresetScenario.objects.filter(day=day).first()
    if existing is not None:
        return existing
    anchor = anchor_for(day)
    anchor_s = anchor.timestamp()
    eph = preset_ephemeris(snapshot, anchor_s)
    orders = preset_orders(anchor_s)
    opps, diags = access_for_orders(
        orders, fleet, eph, (anchor_s, anchor_s + PRESET_SPAN_H * 3600.0)
    )
    try:
        with transaction.atomic():
            return PresetScenario.objects.create(
                day=day,
                snapshot=snapshot,
                anchor_at=anchor,
                orders_json=serde.orders_to_json(orders),
                opportunities_json=serde.opportunities_to_json(opps),
                diagnostics_json=serde.diagnostics_to_json(diags),
                built_at=datetime.now(UTC),
            )
    except IntegrityError:  # built concurrently by another process
        return PresetScenario.objects.get(day=day)


def _covering(now: datetime) -> PresetScenario | None:
    """The newest preset whose span [anchor, anchor + PRESET_SPAN_H) holds now. Today's preset
    is the newest one that can, so it wins whenever it exists. JSON columns are deferred."""
    return (
        PresetScenario.objects.defer(*JSON_FIELDS)
        .filter(anchor_at__lte=now, anchor_at__gt=now - SPAN)
        .order_by("-anchor_at")
        .first()
    )


def preset_for(now: datetime) -> PresetScenario:
    """Today's preset, else the newest one whose span still covers now (the plan horizon is
    then clipped to its span end). Only when none covers now is today's preset built here,
    once, under an advisory lock."""
    found = _covering(now)
    if found is not None:
        return found
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", [BUILD_LOCK_KEY])
        found = _covering(now)
        if found is not None:
            return found
        day = now.astimezone(UTC).date()
        log.warning("no preset covers %s; building the %s preset inside a request", now, day)
        fleet, snapshot = current_fleet()
        return build_preset(day, fleet, snapshot)


__all__ = ["anchor_for", "build_preset", "preset_for", "span_end"]
