"""
python manage.py update_daily_totals            # last 3 days
python manage.py update_daily_totals --days 10

Integrates the live readings (power x time) into kWh per day and stores them in
DailyConsumption. Days that came from the eWeLink history export are never
overwritten (the export is the exact value).
Gaps longer than 10 minutes (sync_plugs not running) are not counted, and the share of the
day that was really covered is stored as `coverage` (the forecast ignores days below 90%).

Place in: monitoring/management/commands/update_daily_totals.py
"""
from collections import defaultdict
from datetime import datetime, time, timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from devices.models import Device
from monitoring.models import DailyConsumption, DeviceeReading

MAX_GAP = timedelta(minutes=10)


def integrate(readings):
    """readings: list of (datetime, watts) sorted by time -> ({local date: kWh}, {local date: seconds covered})."""
    kwh, covered = defaultdict(float), defaultdict(float)
    for (t1, p1), (t2, _) in zip(readings, readings[1:]):
        gap = t2 - t1
        if gap <= MAX_GAP:
            day = timezone.localtime(t1).date()
            kwh[day] += p1 * gap.total_seconds() / 3.6e6
            covered[day] += gap.total_seconds()
    return kwh, covered


class Command(BaseCommand):
    help = "Turn live readings into daily kWh totals."

    def add_arguments(self, parser):
        parser.add_argument("--days", type=int, default=3, help="how many days back to recompute")

    def handle(self, *args, **opts):
        first_day = timezone.localdate() - timedelta(days=opts["days"] - 1)
        since = timezone.make_aware(datetime.combine(first_day, time.min))
        saved = 0
        for device in Device.objects.all():
            readings = list(DeviceeReading.objects.filter(device=device, recorded_at__gte=since)
                            .order_by("recorded_at").values_list("recorded_at", "power"))
            kwh_by_day, covered_by_day = integrate(readings)
            for day, value in kwh_by_day.items():
                existing = DailyConsumption.objects.filter(device=device, day=day).first()
                if existing and existing.source == "history":
                    continue
                DailyConsumption.objects.update_or_create(
                    device=device, day=day,
                    defaults={"kwh": round(value, 4), "source": "live",
                              "coverage": round(min(1.0, covered_by_day[day] / 86400), 3)})
                saved += 1
        self.stdout.write(self.style.SUCCESS(f"Updated {saved} daily total(s)."))