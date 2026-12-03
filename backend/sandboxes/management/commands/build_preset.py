from datetime import UTC, date, datetime

from django.core.management.base import BaseCommand, CommandError

from backend.fleet.services import current_fleet
from backend.sandboxes import presets
from backend.sandboxes.models import PresetScenario


class Command(BaseCommand):
    help = "Build the preset scenario for a day (default today, UTC) on the newest good orbits."

    def add_arguments(self, parser):
        parser.add_argument("--day", help="YYYY-MM-DD, UTC")

    def handle(self, *args, **options):
        try:
            day = date.fromisoformat(options["day"]) if options["day"] else datetime.now(UTC).date()
        except ValueError as err:
            raise CommandError("--day must be YYYY-MM-DD") from err
        if PresetScenario.objects.filter(day=day).exists():
            preset = PresetScenario.objects.defer(*presets.JSON_FIELDS).get(day=day)
            self.stdout.write(
                f"preset {day.isoformat()} already built (snapshot {preset.snapshot_id})"
            )
            return
        fleet, snapshot = current_fleet()
        preset = presets.build_preset(day, fleet, snapshot)
        count = sum(len(v) for v in preset.opportunities_json.values())
        self.stdout.write(
            f"preset {day.isoformat()}: {len(preset.orders_json)} orders, {count} opportunities, "
            f"snapshot {snapshot.id}"
        )
