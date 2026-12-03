from django.core.management.base import BaseCommand

from backend.fleet import services


class Command(BaseCommand):
    help = "Load the committed orbit fixture as a snapshot (does nothing if it is already there)."

    def handle(self, *args, **options):
        snapshot = services.ensure_fixture_snapshot()
        self.stdout.write(
            f"fixture snapshot {snapshot.id}: epochs {snapshot.epoch_min:%Y-%m-%d %H:%M} to "
            f"{snapshot.epoch_max:%Y-%m-%d %H:%M} UTC"
        )
