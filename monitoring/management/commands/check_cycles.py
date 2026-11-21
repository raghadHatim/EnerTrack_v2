"""
python manage.py check_cycles --device "Dishwasher"

Finds finished dishwasher cycles in DeviceeReading, checks each one with the
trained model, and creates an Alert when a fault is detected.

Place in: monitoring/management/commands/check_cycles.py
(also create empty __init__.py in monitoring/management/ and
monitoring/management/commands/)
"""
from datetime import timedelta

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from analysis.ml.detector import check_cycle, readings_to_cycle
from devices.models import Device
from monitoring.models import Alert, DeviceeReading
from monitoring.notifications import send_alert_email

ACTIVE_W = 9        # above this power the machine is working
END_IDLE_S = 600    # this much idle time after the last activity = cycle finished
TAIL_S = 490        # standby time kept after the last activity (same as in training)
MIN_ACTIVE_S = 600  # ignore short blips (less than 10 minutes of activity)
EDGE_HOURS = 3      # a cycle that starts this close to the start of the window may be cut in half: skip it
CRITICAL = {"heater_fail", "pump_fault"}
FAULT_TEXT = {
    "heater_fail": "Heater did not turn on",
    "weak_heater": "Heater is weak (low power, long heating)",
    "long_heating": "Heating took much longer than normal",
    "pump_fault": "Pump power is abnormal",
    "interrupted": "Cycle stopped before finishing",
    "high_standby": "High standby power after the cycle",
}


def split_cycles(readings):
    """readings: list of (datetime, watts) sorted by time -> list of finished cycles.
    Each cycle is a list of (datetime, watts)."""
    cycles, start, last_active = [], None, None
    for i, (t, p) in enumerate(readings):
        if p > ACTIVE_W:
            if start is None:
                start = i
            last_active = i
        elif start is not None and (t - readings[last_active][0]).total_seconds() >= END_IDLE_S:
            cut = readings[last_active][0] + timedelta(seconds=TAIL_S)
            cycle = [r for r in readings[start:i + 1] if r[0] <= cut]
            active_s = (readings[last_active][0] - readings[start][0]).total_seconds()
            if active_s >= MIN_ACTIVE_S:
                cycles.append(cycle)
            start = last_active = None
    return cycles  # a cycle still running at the end is ignored


class Command(BaseCommand):
    help = "Check finished dishwasher cycles and create alerts for faults."

    def add_arguments(self, parser):
        parser.add_argument("--device", required=True, help="Device id or name")
        parser.add_argument("--days", type=int, default=30, help="Look back this many days")
        parser.add_argument("--no-email", action="store_true", help="create alerts without sending e-mails")

    def handle(self, *args, **opts):
        key = opts["device"]
        device = (Device.objects.filter(pk=key).first() if key.isdigit() else None) \
            or Device.objects.filter(name__iexact=key).first()
        if device is None:
            names = ", ".join(Device.objects.values_list("name", flat=True))
            raise CommandError(f"Device '{key}' not found. Available: {names}")

        since = timezone.now() - timedelta(days=opts["days"])
        readings = list(
            DeviceeReading.objects.filter(device=device, recorded_at__gte=since)
            .order_by("recorded_at").values_list("recorded_at", "power")
        )
        cycles = split_cycles(readings)
        self.stdout.write(f"{device.name}: {len(readings)} readings, {len(cycles)} finished cycles")

        for cycle in cycles:
            if cycle[0][0] < since + timedelta(hours=EDGE_HOURS):
                continue          # its beginning may be outside the window (it was checked in an earlier run)
            stamp = timezone.localtime(cycle[0][0]).strftime("%Y-%m-%d %H:%M")
            tag = f"[Cycle {stamp}]"
            if Alert.objects.filter(device=device, message__startswith=tag).exists():
                self.stdout.write(f"  {stamp}: already checked")
                continue
            power = readings_to_cycle([t for t, _ in cycle], [p for _, p in cycle])
            result = check_cycle(power)
            if result["is_fault"]:
                alert = Alert.objects.create(
                    device=device,
                    message=(f"{tag} {FAULT_TEXT.get(result['fault_type'], result['fault_type'])} "
                             f"({result['energy_kwh']} kWh)")[:255],
                    severity="critical" if result["fault_type"] in CRITICAL else "warning",
                )
                self.stdout.write(self.style.ERROR(
                    f"  {stamp}: FAULT {result['fault_type']} ({result['energy_kwh']} kWh)"))
                if not opts["no_email"]:
                    sent, info = send_alert_email(alert)
                    if sent:
                        self.stdout.write(f"      e-mail sent to {info}")
                    else:
                        self.stdout.write(self.style.WARNING(f"      e-mail NOT sent: {info}"))
            else:
                self.stdout.write(self.style.SUCCESS(
                    f"  {stamp}: OK ({result['energy_kwh']} kWh)"))