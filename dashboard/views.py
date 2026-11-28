"""
dashboard/views.py  (replace the whole file)

- Add Device now saves to the database.
- The Devices page now shows the devices in the database, with their latest
  plug reading.
"""
import random
import re
from datetime import timedelta

from django.contrib.auth.decorators import login_required
from django.db import IntegrityError
from django.db.models import Count
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST
from django.utils import timezone

from devices.models import Device
from monitoring.forecast import current_week, forecast_next_week
from monitoring.models import Alert, DeviceeReading  # noqa: F401  (readings are reached via device.readings)

# The pages use short device-type names; the database uses longer ones.
FORM_TO_DB = {
    "dishwasher": "dishwasher",
    "fridge": "refrigerator",
    "washer": "washing_machine",
    "ac": "air_conditioner",
    "other": "other",
}
DB_TO_FORM = {v: k for k, v in FORM_TO_DB.items()}
ID_PREFIX = {"dishwasher": "DW", "fridge": "FR", "washer": "WM", "ac": "AC", "other": "OT"}
# Rated power is required by the database; used when the form leaves it empty.
DEFAULT_POWER = {"dishwasher": 1900, "fridge": 150, "washer": 2000, "ac": 1500, "other": 1000}

STALE_AFTER = timedelta(minutes=5)   # no new reading for this long -> shown as Offline
RUNNING_ABOVE_W = 10                 # above this power the device counts as running


@login_required
def home_view(request):
    devices = list(Device.objects.filter(user=request.user).order_by("created_at"))
    active = Alert.objects.filter(device__user=request.user, is_resolved=False)
    per_device = {row["device_id"]: row["n"]
                  for row in active.order_by().values("device_id").annotate(n=Count("id"))}
    for d in devices:
        d.alert_count = per_device.get(d.pk, 0)
    return render(request, 'dashboard/home.html', {
        "active_alert_count": active.count(),
        "latest_alerts": active.select_related("device")[:5],
        "devices": devices,
        "chart_data": {"week": current_week(request.user), "forecast": forecast_next_week(request.user)},
    })


@login_required
def alerts_view(request):
    # Active alerts first, then resolved ones; newest first inside each group.
    alerts = (Alert.objects.filter(device__user=request.user)
              .select_related("device").order_by("is_resolved", "-created_at"))
    return render(request, 'dashboard/alerts.html', {"alerts": alerts})


@login_required
@require_POST
def alert_resolve_view(request, alert_id):
    alert = get_object_or_404(Alert, pk=alert_id, device__user=request.user)
    alert.is_resolved = True
    alert.save(update_fields=["is_resolved"])
    return redirect("alerts")


def _device_card(device):
    """One device -> the dict the Devices page expects."""
    last = device.readings.order_by("-recorded_at").first()
    fresh = last is not None and timezone.now() - last.recorded_at <= STALE_AFTER
    if last is None:
        status, label = "offline", "No data"
    elif not fresh:
        status, label = "offline", "Offline"
    elif last.power > RUNNING_ABOVE_W:           # real power flow wins over the on/off flag
        status, label = "running", "Running"
    elif not last.is_on:
        status, label = "offline", "Off"
    else:
        status, label = "idle", "Idle"

    live = fresh                                  # show the numbers whenever the reading is recent
    if device.kind == "other" and device.custom_type:
        type_label = device.custom_type
    else:
        type_label = device.get_kind_display()
    return {
        "device_id": device.device_id,
        "name": device.name,
        "device_type": type_label,
        "kind": DB_TO_FORM.get(device.kind, "other"),
        "location": device.location or "",
        "rated_power": device.rated_power,
        "plug_id": device.smart_plug_id or "",
        "status": status,
        "status_label": label,
        "power": round(last.power, 1) if live else 0,
        "voltage": round(last.voltage, 1) if live else 0,
        "current": round(last.current, 2) if live else 0,
    }


@login_required
def devices_view(request):
    devices = [_device_card(d) for d in Device.objects.filter(user=request.user).order_by("created_at")]
    return render(request, 'dashboard/devices.html', {'devices': devices})


@login_required
def devices_live(request):
    """Latest state of the user's devices as JSON (the Devices page polls this)."""
    devices = [_device_card(d) for d in Device.objects.filter(user=request.user).order_by("created_at")]
    return JsonResponse({"devices": devices})


def _new_device_id(kind):
    prefix = ID_PREFIX[kind]
    for _ in range(50):
        candidate = f"{prefix}-{random.randint(100, 999)}"
        if not Device.objects.filter(device_id=candidate).exists():
            return candidate
    return f"{prefix}-{random.randint(10000, 99999)}"


@login_required
def device_add_view(request):
    if request.method != 'POST':
        return render(request, 'dashboard/device_add.html')

    post = request.POST
    kind = post.get("kind", "dishwasher")
    name = post.get("name", "").strip()[:60]
    custom_type = post.get("device_type", "").strip()[:100]
    plug_id = post.get("plug_id", "").strip()[:100]
    location = post.get("location", "").strip()[:100]
    rated_raw = post.get("rated_power", "").strip()
    error = None

    if kind not in FORM_TO_DB:
        error = "Please choose a device type."
    elif not name:
        error = "Please enter a device name."
    elif rated_raw and not (rated_raw.isdigit() and 0 < int(rated_raw) <= 100000):
        error = "Rated power must be a whole number of watts between 1 and 100000."
    elif plug_id:
        other = Device.objects.filter(smart_plug_id=plug_id).first()
        if other:
            error = f"This smart plug is already linked to '{other.name}'."

    if not error:
        rated_power = int(rated_raw) if rated_raw else DEFAULT_POWER[kind]
        device_id = post.get("device_id", "").strip()
        if not re.fullmatch(r"[A-Za-z0-9_-]{3,50}", device_id) or Device.objects.filter(device_id=device_id).exists():
            device_id = _new_device_id(kind)
        for _ in range(3):
            try:
                Device.objects.create(
                    user=request.user,
                    name=name,
                    kind=FORM_TO_DB[kind],
                    rated_power=rated_power,
                    device_id=device_id,
                    custom_type=(custom_type or None) if kind == "other" else None,
                    smart_plug_id=plug_id or None,
                    location=location or None,
                )
                return redirect('devices')
            except IntegrityError:          # the ID was taken a moment ago: try another
                device_id = _new_device_id(kind)
        error = "Could not save the device. Please try again."

    return render(request, 'dashboard/device_add.html', {'received': post, 'error': error})

@login_required
@require_POST
def device_delete_view(request, device_id):
    device = get_object_or_404(Device, device_id=device_id, user=request.user)
    device.delete()
    return JsonResponse({"status": "ok"})