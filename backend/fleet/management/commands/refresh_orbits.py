from django.core.management.base import BaseCommand
from django.utils import timezone

from backend.fleet import services


class Command(BaseCommand):
    help = "Download a CelesTrak orbit snapshot if the request policy allows it."

    def handle(self, *args, **options):
        outcome = services.refresh_orbits(timezone.now())
        fleet, snapshot = services.current_fleet()
        self.stdout.write(
            f"outcome: {outcome}; current snapshot {snapshot.id} ({snapshot.source}), "
            f"{len(fleet.sats)} satellites, epochs {snapshot.epoch_min:%Y-%m-%d %H:%M} to "
            f"{snapshot.epoch_max:%Y-%m-%d %H:%M} UTC"
        )
