from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True

    dependencies = []

    operations = [
        migrations.CreateModel(
            name="FetchAttempt",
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
                ("at", models.DateTimeField(db_index=True)),
                ("status_code", models.IntegerField(blank=True, null=True)),
                ("error", models.TextField(blank=True, default="")),
                ("skip_next_daily", models.BooleanField(default=False)),
            ],
        ),
        migrations.CreateModel(
            name="OrbitSnapshot",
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
                ("fetched_at", models.DateTimeField()),
                (
                    "source",
                    models.CharField(
                        choices=[("fixture", "fixture"), ("celestrak", "celestrak")],
                        max_length=16,
                    ),
                ),
                ("source_url", models.TextField(blank=True, default="")),
                ("csv_text", models.TextField()),
                ("epoch_min", models.DateTimeField()),
                ("epoch_max", models.DateTimeField()),
                ("is_good", models.BooleanField(default=True)),
            ],
            options={
                "indexes": [
                    models.Index(
                        fields=["is_good", "-fetched_at"],
                        name="fleet_orbit_is_good_7f757e_idx",
                    )
                ],
            },
        ),
    ]
