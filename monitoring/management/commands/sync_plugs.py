"""
python manage.py sync_plugs                      # one reading (as before)
python manage.py sync_plugs --loop               # keep collecting every 15 s
python manage.py sync_plugs --loop --interval 30 # every 30 s
python manage.py sync_plugs --loop --max-minutes 90

Stop with Ctrl+C.
"""
import time

from django.core.management.base import BaseCommand
from django.utils import timezone

from monitoring.services import sync_all_devices

MAX_FAILS = 5  # stop after this many failures in a row (avoids hammering / locking the account)


class Command(BaseCommand):
    help = "Fetch plug readings from eWeLink and save them. Use --loop to keep collecting."

    def add_arguments(self, parser):
        parser.add_argument("--loop", action="store_true", help="keep running until Ctrl+C")
        parser.add_argument("--interval", type=int, default=15,
                            help="seconds between readings in loop mode (minimum 5, default 15)")
        parser.add_argument("--max-minutes", type=int, default=0,
                            help="stop after this many minutes (0 = never)")

    def sync_once(self):
        """One sync. Never raises. Returns the list of saved readings ([] on failure)."""
        try:
            return list(sync_all_devices() or [])
        except Exception as e:
            self.stdout.write(self.style.ERROR(f"eWeLink error: {type(e).__name__}: {e}"))
            return []

    def handle(self, *args, **opts):
        if not opts["loop"]:
            saved = self.sync_once()
            if saved:
                self.stdout.write(self.style.SUCCESS(f"Successfully synced {len(saved)} device readings."))
            else:
                self.stdout.write(self.style.WARNING(
                    "No readings, check if devices are configured and online."))
            return

        interval = max(5, opts["interval"])
        deadline = time.monotonic() + opts["max_minutes"] * 60 if opts["max_minutes"] else None
        self.stdout.write(f"Collecting a reading every {interval} s. Press Ctrl+C to stop.")
        fails = 0
        try:
            while True:
                started = time.monotonic()
                saved = self.sync_once()
                now = timezone.localtime().strftime("%H:%M:%S")
                if saved:
                    fails = 0
                    last = saved[-1]
                    self.stdout.write(
                        f"[{now}] saved {len(saved)} reading(s): "
                        f"power = {getattr(last, 'power', '?')} W, "
                        f"voltage = {getattr(last, 'voltage', '?')} V, "
                        f"current = {getattr(last, 'current', '?')} A")
                    wait = interval
                else:
                    fails += 1
                    if fails >= MAX_FAILS:
                        self.stdout.write(self.style.ERROR(
                            f"{MAX_FAILS} failures in a row. Stopping. Check the internet, "
                            "the .env login, and that the plug is online."))
                        return
                    wait = min(300, interval * 2 ** fails)   # back off: 2x, 4x, 8x ...
                    self.stdout.write(self.style.WARNING(
                        f"[{now}] no reading (failure {fails}/{MAX_FAILS}), retrying in {wait} s"))
                if deadline and time.monotonic() + wait >= deadline:
                    self.stdout.write("Reached --max-minutes. Done.")
                    return
                time.sleep(max(0, wait - (time.monotonic() - started)))
        except KeyboardInterrupt:
            self.stdout.write("\nStopped.")