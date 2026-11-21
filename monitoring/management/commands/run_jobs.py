"""
python manage.py run_jobs --every 120

Background jobs, repeated until Ctrl+C:
  1. update_daily_totals  (live readings -> kWh per day, for the charts and the forecast)
  2. check_cycles         (for every dishwasher: finished cycle -> AI check -> alert + e-mail)

Normally started for you by `python manage.py runall`.
Place in: monitoring/management/commands/run_jobs.py
"""
import io
import time

from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.utils import timezone

from devices.models import Device

HEARTBEAT_S = 1800


class Command(BaseCommand):
    help = "Run the periodic jobs (daily totals + cycle checks)."

    def add_arguments(self, parser):
        parser.add_argument("--every", type=int, default=120, help="seconds between rounds (default 120)")

    def run_round(self, seen):
        try:
            call_command("update_daily_totals", days=2, stdout=io.StringIO())
        except Exception as e:
            self.stdout.write(self.style.ERROR(f"daily totals failed: {type(e).__name__}: {e}"))

        for device in Device.objects.filter(kind="dishwasher"):
            buf = io.StringIO()
            try:
                call_command("check_cycles", device=str(device.pk), days=2, stdout=buf)
            except Exception as e:
                self.stdout.write(self.style.ERROR(f"cycle check failed for {device.name}: {type(e).__name__}: {e}"))
                continue
            for line in buf.getvalue().splitlines():          # print every cycle result only once
                if line.startswith("  ") and "already checked" not in line and line not in seen:
                    seen.add(line)
                    self.stdout.write(f"[{device.name}] {line.strip()}")

    def handle(self, *args, **opts):
        every = max(10, opts["every"])
        self.stdout.write(f"Jobs: daily totals + cycle check every {every} s.")
        seen, last_beat = set(), 0.0
        try:
            while True:
                self.run_round(seen)
                if time.monotonic() - last_beat > HEARTBEAT_S:
                    last_beat = time.monotonic()
                    self.stdout.write(f"Jobs alive, last round {timezone.localtime():%H:%M:%S}")
                time.sleep(every)
        except KeyboardInterrupt:
            self.stdout.write("Jobs stopped.")
