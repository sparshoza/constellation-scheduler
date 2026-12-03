import uuid

from django.db import models


class PresetScenario(models.Model):
    """The day's synthetic orders and their access, shared by every sandbox built from it.

    Opportunities and pass records are computed once over the whole span [anchor_at,
    anchor_at + PRESET_SPAN_H] on one orbit snapshot. A preset is never rebuilt in place: its
    opportunity ids are what live sandboxes refer to.
    """

    day = models.DateField(unique=True)
    snapshot = models.ForeignKey("fleet.OrbitSnapshot", on_delete=models.PROTECT)
    anchor_at = models.DateTimeField()
    orders_json = models.JSONField()
    opportunities_json = models.JSONField()
    diagnostics_json = models.JSONField()
    built_at = models.DateTimeField()


class Sandbox(models.Model):
    """One visitor's copy of a preset. It keeps its preset (and so its orbits) for life."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    preset = models.ForeignKey(PresetScenario, on_delete=models.PROTECT)
    created_at = models.DateTimeField()
    last_used_at = models.DateTimeField(db_index=True)
    last_run_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(db_index=True)


class Order(models.Model):
    """A synthetic order in a sandbox.

    Preset orders read their opportunities from the preset; only orders added in the sandbox
    store their own (opportunities_json, diagnostics_json), to keep storage small.
    """

    SUBMITTED = "SUBMITTED"
    STATUSES = ["SUBMITTED", "SCHEDULED", "MOVED", "REJECTED"]

    sandbox = models.ForeignKey(Sandbox, on_delete=models.CASCADE, related_name="orders")
    key = models.CharField(max_length=200)
    order_id = models.CharField(max_length=32)
    name = models.CharField(max_length=200)
    lat = models.FloatField()
    lon = models.FloatField()
    window_start = models.DateTimeField()
    window_end = models.DateTimeField()
    priority = models.PositiveSmallIntegerField()
    max_off_nadir = models.FloatField()
    status = models.CharField(max_length=16, choices=[(s, s) for s in STATUSES], default=SUBMITTED)
    reason_code = models.CharField(max_length=32, blank=True, default="")
    reason_facts = models.JSONField(default=dict, blank=True)
    reason_text = models.TextField(blank=True, default="")
    opportunity_id = models.CharField(max_length=64, null=True, blank=True)
    from_preset = models.BooleanField(default=False)
    opportunities_json = models.JSONField(null=True, blank=True)
    diagnostics_json = models.JSONField(null=True, blank=True)
    created_at = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["sandbox", "key"], name="order_unique_key"),
            models.UniqueConstraint(fields=["sandbox", "order_id"], name="order_unique_id"),
        ]


class Plan(models.Model):
    SOLVERS = ["CPSAT", "GREEDY"]

    sandbox = models.ForeignKey(Sandbox, on_delete=models.CASCADE, related_name="plans")
    solver = models.CharField(max_length=8, choices=[(s, s) for s in SOLVERS])
    status = models.CharField(max_length=16)
    value = models.IntegerField()
    objective = models.BigIntegerField(null=True, blank=True)
    best_bound = models.FloatField(null=True, blank=True)
    solve_ms = models.FloatField()
    summary = models.TextField()
    created_at = models.DateTimeField()

    class Meta:
        indexes = [models.Index(fields=["sandbox", "solver", "-created_at"])]


class Assignment(models.Model):
    plan = models.ForeignKey(Plan, on_delete=models.CASCADE, related_name="assignments")
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="assignments")
    opportunity_id = models.CharField(max_length=64)
    sat_id = models.CharField(max_length=16)
    start = models.DateTimeField()
    end = models.DateTimeField()
    off_nadir = models.FloatField()


class OrderEvent(models.Model):
    """One status change of an order. plan is cleared, not deleted, when old plans are pruned,
    so an order's history outlives the plans that made it."""

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="events")
    plan = models.ForeignKey(
        Plan, on_delete=models.SET_NULL, null=True, blank=True, related_name="events"
    )
    from_status = models.CharField(max_length=16)
    to_status = models.CharField(max_length=16)
    reason_code = models.CharField(max_length=32)
    at = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["order", "plan"], name="event_unique_order_plan")
        ]
