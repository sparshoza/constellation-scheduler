from django.db import models


class OrbitSnapshot(models.Model):
    """One set of public orbital elements, either the committed fixture or a CelesTrak download."""

    SOURCE_FIXTURE = "fixture"
    SOURCE_CELESTRAK = "celestrak"

    fetched_at = models.DateTimeField()
    source = models.CharField(
        max_length=16,
        choices=[(SOURCE_FIXTURE, "fixture"), (SOURCE_CELESTRAK, "celestrak")],
    )
    source_url = models.TextField(blank=True, default="")
    csv_text = models.TextField()
    epoch_min = models.DateTimeField()
    epoch_max = models.DateTimeField()
    is_good = models.BooleanField(default=True)

    class Meta:
        indexes = [models.Index(fields=["is_good", "-fetched_at"])]


class FetchAttempt(models.Model):
    """One request to CelesTrak, written before the request is made."""

    at = models.DateTimeField(db_index=True)
    status_code = models.IntegerField(null=True, blank=True)
    error = models.TextField(blank=True, default="")
    skip_next_daily = models.BooleanField(default=False)
