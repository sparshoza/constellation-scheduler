"""The schema: queries and mutations over the sandbox services."""

from __future__ import annotations

import logging
from datetime import UTC, datetime

import strawberry
from django.db.models import Count
from graphql import GraphQLError
from strawberry.extensions import MaskErrors

from backend.fleet.services import fleet_for_snapshot
from backend.gql import types as t
from backend.gql.context import Context
from backend.gql.inputs import KeyedOrderInput, OrderInput
from backend.sandboxes import models, services

logger = logging.getLogger(__name__)

MAX_BATCH = 50
RUSH_UNAVAILABLE = (
    "No rush window fits before this scenario ends. Reset the sandbox to load a fresh day."
)

Info = strawberry.Info[Context]


def _utc(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _invalid(err: services.ValidationError) -> GraphQLError:
    return GraphQLError(err.message, extensions={"code": "VALIDATION", "field": t.camel(err.field)})


def _submit(ctx: Context, key: str, data: OrderInput) -> t.SubmitOrderResult:
    try:
        row = services.submit_order(ctx.sandbox, key, data.to_service(), ctx.now)
    except services.ValidationError as err:
        return t.ValidationError(field=t.camel(err.field), message=err.message)
    except services.IdempotencyConflict as err:
        return t.IdempotencyConflict(key=err.key, order_id=err.order_id, message=str(err))
    except services.SandboxFull as err:
        return t.SandboxFull(limit=err.limit, message=str(err))
    return t.order_of(row)


def _plan_summary(row: models.Plan | None) -> t.PlanSummary | None:
    if row is None:
        return None
    return t.PlanSummary(
        value=row.value, scheduled_count=row.n, solve_ms=row.solve_ms, status=row.status
    )


def _latest_plan(sandbox: models.Sandbox, solver: str):
    return (
        models.Plan.objects.filter(sandbox=sandbox, solver=solver)
        .annotate(n=Count("assignments"))
        .order_by("-created_at", "-id")
        .first()
    )


@strawberry.type
class Query:
    @strawberry.field
    def sandbox(self, info: Info) -> t.Sandbox:
        sb = info.context.sandbox
        return t.Sandbox(
            id=strawberry.ID(str(sb.id)),
            expires_at=sb.expires_at,
            created_fresh=info.context.created,
        )

    @strawberry.field(description="The fleet of the sandbox's orbit snapshot.")
    def fleet(self, info: Info) -> list[t.Satellite]:
        fleet = fleet_for_snapshot(info.context.snapshot)
        return [t.satellite_of(sat) for sat in fleet.sats]

    @strawberry.field
    def orbit_snapshot(self, info: Info) -> t.OrbitSnapshot:
        return t.snapshot_of(info.context.snapshot)

    @strawberry.field
    def orders(self, info: Info, status: t.OrderStatus | None = None) -> list[t.Order]:
        rows = models.Order.objects.filter(sandbox=info.context.sandbox).order_by("id")
        if status is not None:
            rows = rows.filter(status=status.value)
        return [t.order_of(r) for r in rows]

    @strawberry.field
    def order(self, info: Info, id: str) -> t.Order | None:
        row = models.Order.objects.filter(sandbox=info.context.sandbox, order_id=id).first()
        return None if row is None else t.order_of(row)

    @strawberry.field(description="The latest CP-SAT plan, or null before the first run.")
    def plan(self, info: Info) -> t.Plan | None:
        row = (
            models.Plan.objects.filter(sandbox=info.context.sandbox, solver="CPSAT")
            .order_by("-created_at", "-id")
            .first()
        )
        return None if row is None else t.plan_of(row)

    @strawberry.field(description="The latest CP-SAT and greedy plans side by side.")
    def compare(self, info: Info) -> t.Compare | None:
        sb = info.context.sandbox
        cpsat, greedy = _latest_plan(sb, "CPSAT"), _latest_plan(sb, "GREEDY")
        if cpsat is None and greedy is None:
            return None
        return t.Compare(cpsat=_plan_summary(cpsat), greedy=_plan_summary(greedy))

    @strawberry.field
    def capacity(self, info: Info, bucket_hours: int = 6) -> list[t.CapacityBucket]:
        try:
            buckets = services.capacity(info.context.sandbox, info.context.now, bucket_hours)
        except services.ValidationError as err:
            raise GraphQLError(
                err.message, extensions={"code": "VALIDATION", "field": "bucketHours"}
            ) from None
        return [t.bucket_of(b) for b in buckets]

    @strawberry.field
    def ground_tracks(
        self,
        info: Info,
        sat_ids: list[str],
        from_time: datetime,
        to_time: datetime,
        step_seconds: int = 60,
    ) -> list[t.GroundTrack]:
        try:
            tracks = services.ground_tracks(
                sat_ids,
                _utc(from_time).timestamp(),
                _utc(to_time).timestamp(),
                float(step_seconds),
                sb=info.context.sandbox,
            )
        except ValueError as err:
            raise GraphQLError(str(err), extensions={"code": "BAD_INPUT"}) from None
        return [
            t.GroundTrack(
                sat_id=sat_id, points=[t.TrackPoint(t=ts, lat=lat, lon=lon) for ts, lat, lon in pts]
            )
            for sat_id, pts in tracks.items()
        ]

    @strawberry.field(description="Dry run: could the sandbox take this order? Stores nothing.")
    def can_we_take(self, info: Info, input: OrderInput) -> t.DryRunAnswer:
        try:
            answer = services.dry_run(info.context.sandbox, input.to_service(), info.context.now)
        except services.ValidationError as err:
            raise _invalid(err) from None
        return t.dry_run_of(answer)


@strawberry.type
class Mutation:
    @strawberry.mutation
    def submit_order(self, info: Info, key: str, input: OrderInput) -> t.SubmitOrderResult:
        return _submit(info.context, key, input)

    @strawberry.mutation
    def submit_orders(self, info: Info, items: list[KeyedOrderInput]) -> list[t.SubmitOrderResult]:
        if len(items) > MAX_BATCH:
            raise GraphQLError(
                f"Submit at most {MAX_BATCH} orders at once.", extensions={"code": "BAD_INPUT"}
            )
        return [_submit(info.context, item.key, item.input) for item in items]

    @strawberry.mutation(description="Runs CP-SAT, and greedy on the same input for comparison.")
    def run_schedule(self, info: Info) -> t.RunScheduleResult:
        try:
            plan = services.run_schedule(info.context.sandbox, info.context.now)
        except services.RateLimited as err:
            return t.RateLimited(retry_after_seconds=err.retry_after_seconds)
        return t.plan_of(plan)

    @strawberry.mutation
    def add_rush_order(self, info: Info) -> t.SubmitOrderResult:
        try:
            row = services.add_rush_order(info.context.sandbox, info.context.now)
        except services.ValidationError:
            return t.ValidationError(field="rush", message=RUSH_UNAVAILABLE)
        except services.IdempotencyConflict as err:
            return t.IdempotencyConflict(key=err.key, order_id=err.order_id, message=str(err))
        except services.SandboxFull as err:
            return t.SandboxFull(limit=err.limit, message=str(err))
        return t.order_of(row)

    @strawberry.mutation
    def reset_sandbox(self, info: Info) -> t.Sandbox:
        fresh = services.reset(info.context.sandbox, info.context.now)
        return t.Sandbox(
            id=strawberry.ID(str(fresh.id)),
            expires_at=fresh.expires_at,
            created_fresh=info.context.created,
        )


def _is_expected(error: GraphQLError) -> bool:
    """Errors the caller caused (syntax, validation, input) as opposed to a failure."""
    return error.original_error is None or isinstance(error.original_error, GraphQLError)


class Schema(strawberry.Schema):
    def process_errors(self, errors, execution_context=None) -> None:
        for error in errors:
            if not _is_expected(error):
                logger.error("graphql resolver failed", exc_info=error.original_error)


def _mask_unexpected() -> MaskErrors:
    return MaskErrors(
        should_mask_error=lambda error: not _is_expected(error),
        error_message="Something went wrong on our side.",
    )


schema = Schema(query=Query, mutation=Mutation, extensions=[_mask_unexpected])
