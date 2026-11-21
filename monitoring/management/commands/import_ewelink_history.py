"""
python manage.py import_ewelink_history --device DW-595 "C:/path/History_....csv"

Imports the consumption export from the eWeLink app (columns: data,time,consumption/KWh)
as daily totals. Run it again with a newer export any time: days are overwritten.

Place in: monitoring/management/commands/import_ewelink_history.py
"""
import csv
from collections import defaultdict
from datetime import date

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from devices.models import Device
from monitoring.models import DailyConsumption


class Command(BaseCommand):
    help = "Import an eWeLink consumption export (CSV) as daily kWh totals."

    def add_arguments(self, parser):
        parser.add_argument("csv_file")
        parser.add_argument("--device", required=True, help="Device id (like DW-595), name, or number")

    def handle(self, *args, **opts):
        key = opts["device"]
        device = (Device.objects.filter(pk=key).first() if key.isdigit() else None) \
            or Device.objects.filter(device_id__iexact=key).first() \
            or Device.objects.filter(name__iexact=key).first()
        if device is None:
            raise CommandError(f"Device '{key}' not found. Available: "
                               + ", ".join(Device.objects.values_list("device_id", flat=True)))

        totals = defaultdict(float)
        try:
            with open(opts["csv_file"], newline="", encoding="utf-8-sig") as f:
                for row in csv.reader(f):
                    if len(row) < 3 or not row[0][:1].isdigit():      # skip the header / blank lines
                        continue
                    totals[date.fromisoformat(row[0].strip())] += float(row[2] or 0)
        except FileNotFoundError:
            raise CommandError(f"File not found: {opts['csv_file']}")
        except ValueError as e:
            raise CommandError(f"Unexpected CSV content: {e}")
        if not totals:
            raise CommandError("No data rows found in the file.")

        with transaction.atomic():
            for day, kwh in totals.items():
                DailyConsumption.objects.update_or_create(
                    device=device, day=day, defaults={"kwh": round(kwh, 4), "source": "history", "coverage": 1.0})

        used = sorted(d for d, v in totals.items() if v > 0)
        self.stdout.write(self.style.SUCCESS(
            f"Imported {len(totals)} days ({min(totals)} to {max(totals)}) for {device.name}: "
            f"{sum(totals.values()):.2f} kWh in total."))
        if used:
            self.stdout.write(f"Days with consumption: {len(used)} (first: {used[0]}, last: {used[-1]})")