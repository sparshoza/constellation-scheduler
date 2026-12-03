"""GraphQL output types: plain strawberry types built from the service results.

Satellites appear as SAT-NN everywhere. The real orbit name and NORAD number are only on
`Satellite`, the fleet detail type.
"""

from __future__ import annotations

import enum
from datetime import UTC, datetime
from typing import Annotated

import strawberry
from strawberry.scalars import JSON

from backend.fleet.models import OrbitSnapshot as SnapshotRow
from backend.gql.context import Context
from backend.sandboxes import models, services
from planner import capacity as planner_capacity
from planner import model as pm
from planner.dryrun import DryRunAnswer as ServiceDryRunAnswer


def at(seconds: float) -> datetime:
    return datetime.fromtimestamp(seconds, tz=UTC)


def camel(name: str) -> str:
    head, *rest = name.split("_")
    return head + "".join(part.title() for part in rest)


@strawberry.enum
class OrderStatus(enum.Enum):
    SUBMITTED = "SUBMITTED"
    SCHEDULED = "SCHEDULED"
    MOVED = "MOVED"
    REJECTED = "REJECTED"


@strawberry.enum
class Verdict(enum.Enum):
    YES = "YES"
    YES_WITH_MOVES = "YES_WITH_MOVES"
    NO = "NO"


@strawberry.type
class Sandbox:
    id: strawberry.ID
    expires_at: datetime
    created_fresh: bool


@strawberry.type(
    description="A satellite of the fleet, with the public orbit it is propagated from."
)
class Satellite:
    sat_id: str
    orbit_name: str
    norad: int
    epoch: datetime


@strawberry.type
class OrbitSnapshot:
    source: str
    fetched_at: datetime
    epoch_min: datetime
    epoch_max: datetime


@strawberry.type
class Reason:
    code: str
    text: str
    facts: JSON


@strawberry.type
class Opportunity:
    id: str
    sat_id: str
    start: datetime
    end: datetime
    off_nadir_deg: float


@strawberry.type
class Assignment:
    order_id: str
    opportunity_id: str
    sat_id: str
    start: datetime
    end: datetime
    off_nadir_deg: float


@strawberry.type
class OrderEvent:
    from_status: OrderStatus
    to_status: OrderStatus
    reason_code: str
    at: datetime


@strawberry.type
class Order:
    id: str
    name: str
    lat: float
    lon: float
    window_start: datetime
    window_end: datetime
    priority: int
    max_off_nadir: float
    status: OrderStatus
    reason: Reason | None
    _row: strawberry.Private[models.Order]

    @strawberry.field(description="The order's slot in the current plan, if it has one.")
    def assignment(self, info: strawberry.Info[Context]) -> Assignment | None:
        if self._row.opportunity_id is None:
            return None
        for opp in services.order_opportunities(info.context.sandbox, self._row):
            if opp.id == self._row.opportunity_id:
                return Assignment(
                    order_id=self.id,
                    opportunity_id=opp.id,
                    sat_id=opp.sat_id,
                    start=at(opp.start_s),
                    end=at(opp.end_s),
                    off_nadir_deg=opp.off_nadir_deg,
                )
        return None

    @strawberry.field
    def opportunities(self, info: strawberry.Info[Context]) -> list[Opportunity]:
        return [
            Opportunity(
                id=o.id,
                sat_id=o.sat_id,
                start=at(o.start_s),
                end=at(o.end_s),
                off_nadir_deg=o.off_nadir_deg,
            )
            for o in services.order_opportunities(info.context.sandbox, self._row)
        ]

    @strawberry.field
    def events(self) -> list[OrderEvent]:
        return [
            OrderEvent(
                from_status=OrderStatus(e.from_status),
                to_status=OrderStatus(e.to_status),
                reason_code=e.reason_code,
                at=e.at,
            )
            for e in self._row.events.order_by("at", "id")
        ]


def order_of(row: models.Order) -> Order:
    return Order(
        id=row.order_id,
        name=row.name,
        lat=row.lat,
        lon=row.lon,
        window_start=row.window_start,
        window_end=row.window_end,
        priority=row.priority,
        max_off_nadir=row.max_off_nadir,
        status=OrderStatus(row.status),
        reason=(
            Reason(code=row.reason_code, text=row.reason_text, facts=row.reason_facts)
            if row.reason_code
            else None
        ),
        _row=row,
    )


@strawberry.type
class Plan:
    id: strawberry.ID
    solver: str
    status: str
    value: int
    objective: float | None
    best_bound: float | None
    solve_ms: float
    summary: str
    created_at: datetime
    _row: strawberry.Private[models.Plan]

    @strawberry.field
    def assignments(self) -> list[Assignment]:
        rows = self._row.assignments.select_related("order").order_by("start", "id")
        return [
            Assignment(
                order_id=a.order.order_id,
                opportunity_id=a.opportunity_id,
                sat_id=a.sat_id,
                start=a.start,
                end=a.end,
                off_nadir_deg=a.off_nadir,
            )
            for a in rows
        ]


def plan_of(row: models.Plan) -> Plan:
    return Plan(
        id=strawberry.ID(str(row.pk)),
        solver=row.solver,
        status=row.status,
        value=row.value,
        objective=None if row.objective is None else float(row.objective),
        best_bound=row.best_bound,
        solve_ms=row.solve_ms,
        summary=row.summary,
        created_at=row.created_at,
        _row=row,
    )


@strawberry.type
class PlanSummary:
    value: int
    scheduled_count: int
    solve_ms: float
    status: str


@strawberry.type
class Compare:
    cpsat: PlanSummary | None
    greedy: PlanSummary | None


@strawberry.type
class CapacityBucket:
    sat_id: str
    start: datetime
    end: datetime
    planned: int
    limit: int


def bucket_of(b: planner_capacity.CapacityBucket) -> CapacityBucket:
    return CapacityBucket(
        sat_id=b.sat_id, start=at(b.start_s), end=at(b.end_s), planned=b.planned, limit=b.limit
    )


@strawberry.type
class TrackPoint:
    t: float = strawberry.field(description="Unix seconds, UTC.")
    lat: float
    lon: float


@strawberry.type
class GroundTrack:
    sat_id: str
    points: list[TrackPoint]


@strawberry.type
class DryRunAnswer:
    verdict: Verdict
    assignment: Assignment | None
    moved: list[str]
    bumped: list[str]
    reason: Reason


def dry_run_of(answer: ServiceDryRunAnswer) -> DryRunAnswer:
    slot = answer.assignment
    return DryRunAnswer(
        verdict=Verdict(answer.verdict),
        assignment=(
            None
            if slot is None
            else Assignment(
                order_id=slot.order_id,
                opportunity_id=slot.opportunity_id,
                sat_id=slot.sat_id,
                start=at(slot.start_s),
                end=at(slot.end_s),
                off_nadir_deg=slot.off_nadir_deg,
            )
        ),
        moved=list(answer.moved),
        bumped=list(answer.bumped),
        reason=Reason(code=answer.reason.code, text=answer.reason.text, facts=answer.reason.facts),
    )


@strawberry.type
class ValidationError:
    field: str
    message: str


@strawberry.type
class IdempotencyConflict:
    key: str
    order_id: str
    message: str


@strawberry.type
class SandboxFull:
    limit: int
    message: str


@strawberry.type
class RateLimited:
    retry_after_seconds: float


SubmitOrderResult = Annotated[
    Order | IdempotencyConflict | ValidationError | SandboxFull,
    strawberry.union("SubmitOrderResult"),
]
RunScheduleResult = Annotated[Plan | RateLimited, strawberry.union("RunScheduleResult")]


def satellite_of(sat: pm.FleetSat) -> Satellite:
    epoch = datetime.fromisoformat(sat.omm["EPOCH"])
    return Satellite(
        sat_id=sat.sat_id,
        orbit_name=sat.name,
        norad=sat.norad,
        epoch=epoch if epoch.tzinfo else epoch.replace(tzinfo=UTC),
    )


def snapshot_of(row: SnapshotRow) -> OrbitSnapshot:
    return OrbitSnapshot(
        source=row.source,
        fetched_at=row.fetched_at,
        epoch_min=row.epoch_min,
        epoch_max=row.epoch_max,
    )
