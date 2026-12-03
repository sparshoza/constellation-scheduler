import uuid

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        ("fleet", "0001_initial"),
    ]

    operations = [
        migrations.CreateModel(
            name="Order",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("key", models.CharField(max_length=200)),
                ("order_id", models.CharField(max_length=32)),
                ("name", models.CharField(max_length=200)),
                ("lat", models.FloatField()),
                ("lon", models.FloatField()),
                ("window_start", models.DateTimeField()),
                ("window_end", models.DateTimeField()),
                ("priority", models.PositiveSmallIntegerField()),
                ("max_off_nadir", models.FloatField()),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("SUBMITTED", "SUBMITTED"),
                            ("SCHEDULED", "SCHEDULED"),
                            ("MOVED", "MOVED"),
                            ("REJECTED", "REJECTED"),
                        ],
                        default="SUBMITTED",
                        max_length=16,
                    ),
                ),
                (
                    "reason_code",
                    models.CharField(blank=True, default="", max_length=32),
                ),
                ("reason_facts", models.JSONField(blank=True, default=dict)),
                ("reason_text", models.TextField(blank=True, default="")),
                (
                    "opportunity_id",
                    models.CharField(blank=True, max_length=64, null=True),
                ),
                ("from_preset", models.BooleanField(default=False)),
                ("opportunities_json", models.JSONField(blank=True, null=True)),
                ("diagnostics_json", models.JSONField(blank=True, null=True)),
                ("created_at", models.DateTimeField()),
            ],
        ),
        migrations.CreateModel(
            name="Plan",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "solver",
                    models.CharField(
                        choices=[("CPSAT", "CPSAT"), ("GREEDY", "GREEDY")], max_length=8
                    ),
                ),
                ("status", models.CharField(max_length=16)),
                ("value", models.IntegerField()),
                ("objective", models.BigIntegerField(blank=True, null=True)),
                ("best_bound", models.FloatField(blank=True, null=True)),
                ("solve_ms", models.FloatField()),
                ("summary", models.TextField()),
                ("created_at", models.DateTimeField()),
            ],
        ),
        migrations.CreateModel(
            name="Assignment",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("opportunity_id", models.CharField(max_length=64)),
                ("sat_id", models.CharField(max_length=16)),
                ("start", models.DateTimeField()),
                ("end", models.DateTimeField()),
                ("off_nadir", models.FloatField()),
                (
                    "order",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="assignments",
                        to="sandboxes.order",
                    ),
                ),
                (
                    "plan",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="assignments",
                        to="sandboxes.plan",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="PresetScenario",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("day", models.DateField(unique=True)),
                ("anchor_at", models.DateTimeField()),
                ("orders_json", models.JSONField()),
                ("opportunities_json", models.JSONField()),
                ("diagnostics_json", models.JSONField()),
                ("built_at", models.DateTimeField()),
                (
                    "snapshot",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        to="fleet.orbitsnapshot",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="Sandbox",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4,
                        editable=False,
                        primary_key=True,
                        serialize=False,
                    ),
                ),
                ("created_at", models.DateTimeField()),
                ("last_used_at", models.DateTimeField(db_index=True)),
                ("last_run_at", models.DateTimeField(blank=True, null=True)),
                ("expires_at", models.DateTimeField(db_index=True)),
                (
                    "preset",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        to="sandboxes.presetscenario",
                    ),
                ),
            ],
        ),
        migrations.AddField(
            model_name="plan",
            name="sandbox",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="plans",
                to="sandboxes.sandbox",
            ),
        ),
        migrations.AddField(
            model_name="order",
            name="sandbox",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="orders",
                to="sandboxes.sandbox",
            ),
        ),
        migrations.CreateModel(
            name="OrderEvent",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("from_status", models.CharField(max_length=16)),
                ("to_status", models.CharField(max_length=16)),
                ("reason_code", models.CharField(max_length=32)),
                ("at", models.DateTimeField()),
                (
                    "order",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="events",
                        to="sandboxes.order",
                    ),
                ),
                (
                    "plan",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="events",
                        to="sandboxes.plan",
                    ),
                ),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(
                        fields=("order", "plan"), name="event_unique_order_plan"
                    )
                ],
            },
        ),
        migrations.AddIndex(
            model_name="plan",
            index=models.Index(
                fields=["sandbox", "solver", "-created_at"],
                name="sandboxes_p_sandbox_818adf_idx",
            ),
        ),
        migrations.AddConstraint(
            model_name="order",
            constraint=models.UniqueConstraint(fields=("sandbox", "key"), name="order_unique_key"),
        ),
        migrations.AddConstraint(
            model_name="order",
            constraint=models.UniqueConstraint(
                fields=("sandbox", "order_id"), name="order_unique_id"
            ),
        ),
    ]
