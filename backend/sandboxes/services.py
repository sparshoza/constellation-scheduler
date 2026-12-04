"""Sandboxes: one visitor's orders, plans and history on top of the pure planner.

A sandbox keeps its preset, and so the preset's orbit snapshot, for its whole life. Its fleet and
its one coarse ephemeris come from that snapshot, never from a newer one, so opportunity ids and
revolution keys stay valid. Every live call plans over [now, min(now + HORIZON_H, preset span
end)].

This module is on the request path: it must never import backend.fleet.celestrak.
"""

from __future__ import annotations

import math
import threading
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import numpy as np
from django.db import IntegrityError, transaction

from backend.fleet.services import current_fleet, fleet_for_snapshot, preset_ephemeris
from backend.sandboxes import presets, serde
from backend.sandboxes.models import Assignment, Order, OrderEvent, Plan, PresetScenario, Sandbox
from planner import capacity as planner_capacity
from planner import pipeline
from planner.access import order_access
from planner.dryrun import DryRunAnswer, can_we_take
from planner.geometry import WGS84_A_KM, WGS84_E2
from planner.model import (
    AccessDiagnostics,
    Ephemeris,
    Fleet,
    Opportunity,
    OrderSpec,
    OrderState,
    Reason,
    SolveResult,
    Target,
)
from planner.model import Assignment as Slot
from planner.orbits import propagate
from planner.params import (
    DEFAULT_MAX_OFF_NADIR_DEG,
    FROZEN_WINDOW_S,
    HORIZON_H,
    MAX_LIVE_SANDBOXES,
    MAX_ORDERS_PER_SANDBOX,
    MIN_RUN_INTERVAL_S,
    PRESET_SPAN_H,
    SANDBOX_TTL_H,
)
from planner.rush import next_order_id, pick_rush_order

TTL = timedelta(hours=SANDBOX_TTL_H)
MAX_KEY_LENGTH = 200
MAX_NAME_LENGTH = 200
MAX_OFF_NADIR_LIMIT_DEG = 60.0
MAX_TRACK_SAMPLES = 5000
ORDER_PREFIX, ORDER_ID_WIDTH = "ORD-", 4
RUSH_PREFIX = "RUSH-"
PRESET_KEY_PREFIX = "preset:"
KEPT_CPSAT_PLANS = 2
KEPT_GREEDY_PLANS = 1
_PLACED = ("SCHEDULED", "MOVED")
_PRESET_CACHE_SIZE = 2


# Errors -------------------------------------------------------------------------------------


class ServiceError(Exception):
    """An answer the API returns as a typed error rather than a failure."""


class ValidationError(ServiceError):
    def __init__(self, field: str, message: str):
        super().__init__(f"{field}: {message}")
        self.field = field
        self.message = message


class IdempotencyConflict(ServiceError):
    def __init__(self, key: str, order_id: str):
        super().__init__(f"key {key!r} was already used for {order_id} with a different order")
        self.key = key
        self.order_id = order_id


class SandboxFull(ServiceError):
    def __init__(self, limit: int):
        super().__init__(f"a sandbox holds at most {limit} orders")
        self.limit = limit


class RateLimited(ServiceError):
    def __init__(self, retry_after_seconds: float):
        super().__init__(f"try again in {retry_after_seconds:.1f} s")
        self.retry_after_seconds = retry_after_seconds


# Input --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class OrderInput:
    """A new order as a visitor submits it. Equal inputs are the same order for idempotency."""

    name: str
    lat: float
    lon: float
    window_start: datetime
    window_end: datetime
    priority: int
    max_off_nadir: float = DEFAULT_MAX_OFF_NADIR_DEG

    def to_spec(self, order_id: str) -> OrderSpec:
        return OrderSpec(
            id=order_id,
            name=self.name,
            target=Target(float(self.lat), float(self.lon)),
            window_start_s=self.window_start.timestamp(),
            window_end_s=self.window_end.timestamp(),
            priority=self.priority,
            max_off_nadir_deg=float(self.max_off_nadir),
        )


def _input_of(row: Order) -> OrderInput:
    return OrderInput(
        name=row.name,
        lat=row.lat,
        lon=row.lon,
        window_start=row.window_start,
        window_end=row.window_end,
        priority=row.priority,
        max_off_nadir=row.max_off_nadir,
    )


def _finite_number(value: object) -> bool:
    return (
        isinstance(value, int | float)
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _aware(value: object) -> bool:
    return isinstance(value, datetime) and value.utcoffset() is not None


def validate(data: OrderInput, now: datetime, horizon_end_at: datetime) -> None:
    """Raise ValidationError naming the first bad field (spec Review Focus 1). The window must
    end by the clipped plan horizon end."""
    if not isinstance(data.name, str) or not data.name.strip():
        raise ValidationError("name", "Give the order a name.")
    if len(data.name) > MAX_NAME_LENGTH:
        raise ValidationError("name", f"Use at most {MAX_NAME_LENGTH} characters.")
    if not _finite_number(data.lat) or not -90.0 <= data.lat <= 90.0:
        raise ValidationError("lat", "Latitude must be between -90 and 90 degrees.")
    if not _finite_number(data.lon) or not -180.0 <= data.lon <= 180.0:
        raise ValidationError("lon", "Longitude must be between -180 and 180 degrees.")
    if not _aware(data.window_start):
        raise ValidationError("window_start", "Give the window start as a UTC time.")
    if not _aware(data.window_end):
        raise ValidationError("window_end", "Give the window end as a UTC time.")
    if data.window_end <= data.window_start:
        raise ValidationError("window_end", "The window must end after it starts.")
    if data.window_end <= now:
        raise ValidationError("window_end", "The window is already over.")
    if data.window_start >= horizon_end_at:
        ends = f"{horizon_end_at:%Y-%m-%d %H:%M} UTC"
        raise ValidationError("window_start", f"The window must start before {ends}.")
    if data.window_end > horizon_end_at:
        # Every order is decided inside one plan horizon, so its reason can speak of the whole
        # window; this also bounds how much access one order can bring into a solve.
        h = horizon_end_at.astimezone(UTC)
        ends = f"{h:%a} {h.day} {h:%b %H:%M} UTC"
        raise ValidationError(
            "window_end", f"The window must end by {ends}, the end of the plan horizon."
        )
    if isinstance(data.priority, bool) or not isinstance(data.priority, int):
        raise ValidationError("priority", "Priority must be a whole number from 1 to 5.")
    if not 1 <= data.priority <= 5:
        raise ValidationError("priority", "Priority must be from 1 to 5.")
    if not _finite_number(data.max_off_nadir) or not (
        0.0 < data.max_off_nadir <= MAX_OFF_NADIR_LIMIT_DEG
    ):
        raise ValidationError(
            "max_off_nadir", "Max off-nadir must be above 0 and at most 60 degrees."
        )


# Time ---------------------------------------------------------------------------------------


def _at(seconds: float) -> datetime:
    return datetime.fromtimestamp(seconds, tz=UTC)


def _preset_span_end(preset: PresetScenario) -> datetime:
    return preset.anchor_at + timedelta(hours=PRESET_SPAN_H)


def horizon_end(sb: Sandbox, now: datetime) -> datetime:
    """End of the plan horizon: now + HORIZON_H, clipped to the end of the sandbox's preset."""
    return min(now + timedelta(hours=HORIZON_H), _preset_span_end(sb.preset))


# Preset data, parsed once per process -------------------------------------------------------


@dataclass(frozen=True)
class _PresetData:
    orders: list[OrderSpec]
    opps: dict[str, list[Opportunity]]
    diags: dict[str, AccessDiagnostics]


_preset_cache: dict[int, _PresetData] = {}
_preset_lock = threading.Lock()  # guards fills and evictions across request threads


def clear_preset_cache() -> None:
    with _preset_lock:
        _preset_cache.clear()


def _preset_data(preset_id: int) -> _PresetData:
    data = _preset_cache.get(preset_id)
    if data is None:
        row = PresetScenario.objects.only(*presets.JSON_FIELDS).get(pk=preset_id)
        data = _PresetData(
            orders=serde.orders_from_json(row.orders_json),
            opps=serde.opportunities_from_json(row.opportunities_json),
            diags=serde.diagnostics_from_json(row.diagnostics_json),
        )
        with _preset_lock:
            if preset_id in _preset_cache:  # another thread filled it meanwhile
                return _preset_cache[preset_id]
            while len(_preset_cache) >= _PRESET_CACHE_SIZE:
                _preset_cache.pop(next(iter(_preset_cache)))
            _preset_cache[preset_id] = data
    return data


def _sandboxes():
    """Sandboxes with their preset row, without the preset's large JSON columns."""
    return Sandbox.objects.select_related("preset").defer(
        *(f"preset__{f}" for f in presets.JSON_FIELDS)
    )


def _orbits(sb: Sandbox) -> tuple[Fleet, Ephemeris]:
    snapshot = sb.preset.snapshot
    return fleet_for_snapshot(snapshot), preset_ephemeris(snapshot, sb.preset.anchor_at.timestamp())


# Sandbox lifecycle --------------------------------------------------------------------------


def _parse_id(sandbox_id: str | None) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(sandbox_id)) if sandbox_id else None
    except (ValueError, TypeError, AttributeError):
        return None


def get_or_create_sandbox(sandbox_id: str | None, now: datetime) -> tuple[Sandbox, bool]:
    """The live sandbox for sandbox_id, touched (its expiry moves to now + SANDBOX_TTL_H), or a
    new one when the id is missing, malformed, unknown, expired, or its preset no longer covers
    now. The bool is True when a sandbox was created."""
    parsed = _parse_id(sandbox_id)
    sb = _sandboxes().filter(pk=parsed).first() if parsed is not None else None
    if sb is not None:
        if sb.expires_at > now and _preset_span_end(sb.preset) > now:
            expires = now + TTL
            Sandbox.objects.filter(pk=sb.pk).update(last_used_at=now, expires_at=expires)
            sb.last_used_at, sb.expires_at = now, expires
            return sb, False
        sb.delete()
    return _create(now), True


def _create(now: datetime, sandbox_id: uuid.UUID | None = None) -> Sandbox:
    preset = presets.preset_for(now)
    with transaction.atomic():
        _enforce_live_cap()
        sb = Sandbox.objects.create(
            id=sandbox_id or uuid.uuid4(),
            preset=preset,
            created_at=now,
            last_used_at=now,
            expires_at=now + TTL,
        )
        _seed(sb, now)
    return sb


def _enforce_live_cap() -> None:
    """Make room for one more sandbox under MAX_LIVE_SANDBOXES, least recently used first."""
    excess = Sandbox.objects.count() - MAX_LIVE_SANDBOXES + 1
    if excess > 0:
        oldest = Sandbox.objects.order_by("last_used_at").values_list("pk", flat=True)[:excess]
        Sandbox.objects.filter(pk__in=list(oldest)).delete()


def _seed(sb: Sandbox, now: datetime) -> None:
    """Copy the preset orders whose window ends after now + FROZEN_WINDOW_S, each window
    clipped to start at now, all SUBMITTED. Their opportunities stay in the preset."""
    now_s = now.timestamp()
    Order.objects.bulk_create(
        [
            Order(
                sandbox=sb,
                key=f"{PRESET_KEY_PREFIX}{o.id}",
                order_id=o.id,
                name=o.name,
                lat=o.target.lat_deg,
                lon=o.target.lon_deg,
                window_start=_at(max(o.window_start_s, now_s)),
                window_end=_at(o.window_end_s),
                priority=o.priority,
                max_off_nadir=o.max_off_nadir_deg,
                from_preset=True,
                created_at=now,
            )
            for o in _preset_data(sb.preset_id).orders
            if o.window_end_s > now_s + FROZEN_WINDOW_S
        ]
    )


def reset(sb: Sandbox, now: datetime) -> Sandbox:
    """Delete the sandbox and everything in it, then create it again under the same id."""
    with transaction.atomic():
        Sandbox.objects.filter(pk=sb.pk).delete()
        return _create(now, sb.pk)


def purge_expired(now: datetime) -> int:
    """Delete sandboxes that expired by now; returns how many."""
    _total, per_model = Sandbox.objects.filter(expires_at__lte=now).delete()
    return per_model.get(Sandbox._meta.label, 0)


# Loading a sandbox for the planner ----------------------------------------------------------


@dataclass(frozen=True)
class _World:
    rows: dict[str, Order]
    orders: list[OrderSpec]
    states: dict[str, OrderState]
    opps: dict[str, list[Opportunity]]
    diags: dict[str, AccessDiagnostics]
    fleet: Fleet
    eph: Ephemeris


def _spec_of(row: Order) -> OrderSpec:
    return OrderSpec(
        id=row.order_id,
        name=row.name,
        target=Target(row.lat, row.lon),
        window_start_s=row.window_start.timestamp(),
        window_end_s=row.window_end.timestamp(),
        priority=row.priority,
        max_off_nadir_deg=row.max_off_nadir,
    )


def _state_of(row: Order) -> OrderState:
    reason = Reason(row.reason_code, row.reason_facts, row.reason_text) if row.reason_code else None
    return OrderState(row.order_id, row.status, row.opportunity_id, reason)


def _load(sb: Sandbox) -> _World:
    """The sandbox as planner inputs: stored, unwindowed opportunities (the preset's for preset
    orders, the order's own otherwise)."""
    preset = _preset_data(sb.preset_id)
    rows = {r.order_id: r for r in Order.objects.filter(sandbox=sb).order_by("id")}
    opps: dict[str, list[Opportunity]] = {}
    diags: dict[str, AccessDiagnostics] = {}
    for oid, r in rows.items():
        if r.from_preset:
            opps[oid], diags[oid] = preset.opps[oid], preset.diags[oid]
        else:
            opps[oid] = [serde.opportunity_from_json(d) for d in r.opportunities_json]
            diags[oid] = serde.diagnostic_from_json(r.diagnostics_json)
    fleet, eph = _orbits(sb)
    return _World(
        rows=rows,
        orders=[_spec_of(r) for r in rows.values()],
        states={oid: _state_of(r) for oid, r in rows.items()},
        opps=opps,
        diags=diags,
        fleet=fleet,
        eph=eph,
    )


def order_opportunities(sb: Sandbox, row: Order) -> list[Opportunity]:
    """The stored, unwindowed opportunities of one order of the sandbox."""
    if row.from_preset:
        return _preset_data(sb.preset_id).opps[row.order_id]
    return [serde.opportunity_from_json(d) for d in row.opportunities_json or []]


def _current_slots(world: _World) -> list[Slot]:
    """The current plan: each SCHEDULED or MOVED order on its stored opportunity."""
    out = []
    for oid, state in world.states.items():
        if state.status not in _PLACED or state.opportunity_id is None:
            continue
        p = next((o for o in world.opps[oid] if o.id == state.opportunity_id), None)
        if p is None:
            raise ValueError(
                f"{oid} is {state.status} on {state.opportunity_id}, which is not one of its "
                "stored opportunities"
            )
        out.append(Slot(oid, p.id, p.sat_id, p.start_s, p.end_s, p.off_nadir_deg))
    return out


# Orders -------------------------------------------------------------------------------------


def _replay(row: Order, key: str, data: OrderInput) -> Order:
    if _input_of(row) != data:
        raise IdempotencyConflict(key, row.order_id)
    return row


def submit_order(sb: Sandbox, key: str, data: OrderInput, now: datetime) -> Order:
    """Add an order, or return the stored one when key was used before with an equal payload.

    Raises IdempotencyConflict (key used with a different payload), ValidationError (nothing is
    stored) or SandboxFull. Access is computed once, over the preset span on the sandbox's own
    ephemeris, and stored on the order.
    """
    return _submit(sb, key, data, now, ORDER_PREFIX, ORDER_ID_WIDTH)


def _submit(
    sb: Sandbox, key: str, data: OrderInput, now: datetime, prefix: str, width: int
) -> Order:
    if not isinstance(key, str) or not key or len(key) > MAX_KEY_LENGTH:
        raise ValidationError("key", f"Use a key of 1 to {MAX_KEY_LENGTH} characters.")
    existing = Order.objects.filter(sandbox=sb, key=key).first()
    if existing is not None:
        return _replay(existing, key, data)
    validate(data, now, horizon_end(sb, now))
    if Order.objects.filter(sandbox=sb).count() >= MAX_ORDERS_PER_SANDBOX:
        raise SandboxFull(MAX_ORDERS_PER_SANDBOX)

    fleet, eph = _orbits(sb)
    anchor_s = sb.preset.anchor_at.timestamp()
    span = (anchor_s, anchor_s + PRESET_SPAN_H * 3600.0)
    preset_ids = [o.id for o in _preset_data(sb.preset_id).orders]
    for _attempt in range(3):
        used = list(Order.objects.filter(sandbox=sb).values_list("order_id", flat=True))
        spec = data.to_spec(next_order_id([*preset_ids, *used], prefix, width))
        opps, diag = order_access(spec, fleet, eph, span)
        try:
            with transaction.atomic():
                return Order.objects.create(
                    sandbox=sb,
                    key=key,
                    order_id=spec.id,
                    name=data.name,
                    lat=data.lat,
                    lon=data.lon,
                    window_start=data.window_start,
                    window_end=data.window_end,
                    priority=data.priority,
                    max_off_nadir=data.max_off_nadir,
                    from_preset=False,
                    opportunities_json=[serde.opportunity_to_json(o) for o in opps],
                    diagnostics_json=serde.diagnostic_to_json(diag),
                    created_at=now,
                )
        except IntegrityError:
            # Another request stored this key (answer as a replay) or took this order id first
            # (try the next id).
            existing = Order.objects.filter(sandbox=sb, key=key).first()
            if existing is not None:
                return _replay(existing, key, data)
    raise IntegrityError(f"could not assign an order id in sandbox {sb.pk}")


def add_rush_order(sb: Sandbox, now: datetime) -> Order:
    """A priority-5 order aimed at the busiest part of the current plan, submitted like any
    other order with a fresh key."""
    world = _load(sb)
    now_s = now.timestamp()
    spec = pick_rush_order(
        world.states,
        world.opps,
        _current_slots(world),
        world.fleet,
        world.eph,
        now_s,
        orders=world.orders,
        diags=world.diags,
        horizon_end_s=horizon_end(sb, now).timestamp(),
    )
    data = OrderInput(
        name=spec.name,
        lat=spec.target.lat_deg,
        lon=spec.target.lon_deg,
        window_start=_at(spec.window_start_s),
        window_end=_at(spec.window_end_s),
        priority=spec.priority,
        max_off_nadir=spec.max_off_nadir_deg,
    )
    return _submit(sb, f"rush-{uuid.uuid4()}", data, now, RUSH_PREFIX, 0)


def dry_run(sb: Sandbox, data: OrderInput, now: datetime) -> DryRunAnswer:
    """Could the sandbox take this order now? Pure: nothing is written (spec 7.9)."""
    end = horizon_end(sb, now)
    validate(data, now, end)
    world = _load(sb)
    preset_ids = [o.id for o in _preset_data(sb.preset_id).orders]
    candidate = data.to_spec(
        next_order_id([*preset_ids, *world.rows], ORDER_PREFIX, ORDER_ID_WIDTH)
    )
    return can_we_take(
        candidate,
        world.orders,
        world.states,
        world.opps,
        world.diags,
        world.fleet,
        world.eph,
        now.timestamp(),
        horizon_end_s=end.timestamp(),
    )


# Planning -----------------------------------------------------------------------------------


def _greedy_summary(result: SolveResult, total: int) -> str:
    def n(count: int, word: str) -> str:
        return f"{count} {word}" if count == 1 else f"{count} {word}s"

    return (
        f"Greedy scheduled {len(result.assignments)} of {n(total, 'order')}, "
        f"{n(result.value, 'value point')}, solved in {result.solve_ms / 1000.0:.1f} s."
    )


def _store_plan(
    sb: Sandbox, result: SolveResult, summary: str, rows: dict[str, Order], now: datetime
) -> Plan:
    plan = Plan.objects.create(
        sandbox=sb,
        solver=result.solver,
        status=result.status,
        value=result.value,
        objective=result.objective,
        best_bound=result.best_bound,
        solve_ms=result.solve_ms,
        summary=summary,
        created_at=now,
    )
    Assignment.objects.bulk_create(
        [
            Assignment(
                plan=plan,
                order=rows[a.order_id],
                opportunity_id=a.opportunity_id,
                sat_id=a.sat_id,
                start=_at(a.start_s),
                end=_at(a.end_s),
                off_nadir=a.off_nadir_deg,
            )
            for a in result.assignments.values()
        ]
    )
    return plan


def _prune_plans(sb: Sandbox) -> None:
    """Keep the latest KEPT_CPSAT_PLANS CP-SAT plans and the latest greedy plan."""
    keep: list[int] = []
    for solver, count in (("CPSAT", KEPT_CPSAT_PLANS), ("GREEDY", KEPT_GREEDY_PLANS)):
        recent = Plan.objects.filter(sandbox=sb, solver=solver).order_by("-created_at", "-id")
        keep.extend(recent.values_list("id", flat=True)[:count])
    Plan.objects.filter(sandbox=sb).exclude(id__in=keep).delete()


def run_schedule(sb: Sandbox, now: datetime) -> Plan:
    """Plan the sandbox at now and store the result; returns the CP-SAT plan.

    Runs on one sandbox are serialized by a row lock. A run within MIN_RUN_INTERVAL_S of the
    last accepted one raises RateLimited. In one transaction: CP-SAT and greedy plans with their
    assignments, every order's status, slot and reason from its decision, one OrderEvent per
    order whose status changed, and pruning of old plans. REJECTED orders pass through.
    """
    with transaction.atomic():
        locked = _sandboxes().select_for_update(of=("self",)).get(pk=sb.pk)
        if locked.last_run_at is not None:
            wait = MIN_RUN_INTERVAL_S - (now - locked.last_run_at).total_seconds()
            if wait > 0:
                raise RateLimited(round(min(wait, MIN_RUN_INTERVAL_S), 3))
        world = _load(locked)
        out = pipeline.plan(
            world.orders,
            world.states,
            world.opps,
            world.diags,
            world.fleet,
            now.timestamp(),
            horizon_end_s=horizon_end(locked, now).timestamp(),
        )
        solved = sum(1 for s in world.states.values() if s.status != "REJECTED")
        plan = _store_plan(locked, out.cpsat, out.summary, world.rows, now)
        _store_plan(locked, out.greedy, _greedy_summary(out.greedy, solved), world.rows, now)

        updated, events = [], []
        for oid, d in out.decisions.items():
            row = world.rows[oid]
            new = (d.status, d.opportunity_id, d.reason.code, d.reason.facts, d.reason.text)
            old = (
                row.status,
                row.opportunity_id,
                row.reason_code,
                row.reason_facts,
                row.reason_text,
            )
            if new == old:
                continue
            if d.status != row.status:
                events.append(
                    OrderEvent(
                        order=row,
                        plan=plan,
                        from_status=row.status,
                        to_status=d.status,
                        reason_code=d.reason.code,
                        at=now,
                    )
                )
            (
                row.status,
                row.opportunity_id,
                row.reason_code,
                row.reason_facts,
                row.reason_text,
            ) = new
            updated.append(row)
        Order.objects.bulk_update(
            updated, ["status", "opportunity_id", "reason_code", "reason_facts", "reason_text"]
        )
        OrderEvent.objects.bulk_create(events)
        locked.last_run_at = now
        locked.save(update_fields=["last_run_at"])
        _prune_plans(locked)
    sb.last_run_at = now
    return plan


# Read-only views ----------------------------------------------------------------------------


def capacity(
    sb: Sandbox, now: datetime, bucket_h: int = 6
) -> list[planner_capacity.CapacityBucket]:
    """Planned collections against the limit per satellite and bucket over the horizon."""
    if (
        isinstance(bucket_h, bool)
        or not isinstance(bucket_h, int)
        or not 1 <= bucket_h <= HORIZON_H
    ):
        raise ValidationError("bucket_h", f"Bucket size must be 1 to {HORIZON_H} hours.")
    world = _load(sb)
    return planner_capacity.capacity(
        _current_slots(world),
        world.eph,
        world.fleet,
        now.timestamp(),
        horizon_end(sb, now).timestamp(),
        bucket_h,
    )


def _lat_lon(ecef_km: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Geodetic latitude and longitude in degrees of ECEF points (..., 3), WGS84."""
    x, y, z = ecef_km[..., 0], ecef_km[..., 1], ecef_km[..., 2]
    p = np.hypot(x, y)
    lat = np.arctan2(z, p * (1.0 - WGS84_E2))
    for _ in range(4):
        n = WGS84_A_KM / np.sqrt(1.0 - WGS84_E2 * np.sin(lat) ** 2)
        h = p / np.cos(lat) - n
        lat = np.arctan2(z, p * (1.0 - WGS84_E2 * n / (n + h)))
    return np.degrees(lat), np.degrees(np.arctan2(y, x))


def ground_tracks(
    sat_ids: list[str], from_s: float, to_s: float, step_s: float, sb: Sandbox | None = None
) -> dict[str, list[tuple[float, float, float]]]:
    """(time_s, lat_deg, lon_deg) samples of each satellite's ground track.

    With a sandbox, the satellites come from its preset's orbit snapshot, the same orbits its
    plan uses. Without one, from the newest good snapshot.
    """
    if not (math.isfinite(from_s) and math.isfinite(to_s) and to_s > from_s):
        raise ValueError("the track must end after it starts")
    if not (math.isfinite(step_s) and step_s > 0):
        raise ValueError("the step must be positive")
    if (to_s - from_s) / step_s + 1 > MAX_TRACK_SAMPLES:
        raise ValueError(f"at most {MAX_TRACK_SAMPLES} samples per satellite")
    fleet = fleet_for_snapshot(sb.preset.snapshot) if sb is not None else current_fleet()[0]
    try:
        sats = tuple(fleet.by_id(s) for s in dict.fromkeys(sat_ids))
    except KeyError as err:
        raise ValueError(f"unknown satellite {err.args[0]}") from None
    if not sats:
        return {}
    eph = propagate(
        Fleet(sats=sats, epoch_s=fleet.epoch_s, source=fleet.source), from_s, to_s, step_s
    )
    keep = eph.times_s <= to_s
    times = eph.times_s[keep]
    lat, lon = _lat_lon(eph.ecef_km[:, keep, :])
    return {
        sat.sat_id: [
            (float(t), float(a), float(b)) for t, a, b in zip(times, lat[i], lon[i], strict=True)
        ]
        for i, sat in enumerate(sats)
    }


__all__ = [
    "IdempotencyConflict",
    "OrderInput",
    "RateLimited",
    "SandboxFull",
    "ServiceError",
    "ValidationError",
    "add_rush_order",
    "capacity",
    "dry_run",
    "get_or_create_sandbox",
    "ground_tracks",
    "horizon_end",
    "order_opportunities",
    "purge_expired",
    "reset",
    "run_schedule",
    "submit_order",
    "validate",
]
