from .ewelink.client import Client
from devices.models import Device
from .models import DeviceeReading 
import asyncio
from django.conf import settings

# Readings outside these limits are impossible for this plug (it supports at most ~4000 W / 16 A).
MAX_POWER_W = 4000
MAX_VOLTAGE_V = 300
MAX_CURRENT_A = 20

# Connecting to eWeLink servers and fetching data
async def fetch_all_plugs_data():
    client=None
    try:
        client = Client(email=settings.EWELINK_EMAIL, password=settings.EWELINK_PASSWORD, region=settings.EWELINK_REGION)
        await client.login()

        plugs_map = {}
        for plug in client.devices:
             plugs_map[plug.id] = {
                    "online": plug.online,
                    "params": plug.params
                }
        return plugs_map 

    except Exception as e:
        print(f"Error connecting to eWeLink: {e}")
        return {}

    finally:
        current_task = asyncio.current_task()
        bg_tasks = [task for task in asyncio.all_tasks() if task is not current_task]
        for task in bg_tasks:
            task.cancel()
        if bg_tasks:
            await asyncio.gather(*bg_tasks, return_exceptions=True)
        if client:
            # Closing must never raise: it used to hide the real connection error
            try:
                if client.ws and not client.ws.closed:
                    await client.ws.close()
            except Exception:
                pass
            try:
                if getattr(client.http, "session", None) and not client.http.session.closed:
                    await client.http.session.close()
            except Exception:
                pass

def _is_switch_on(params):
    """The plug reports its relay as params["switches"][0].switch (this plug) or params["switch"]."""
    state = params.get("switch")
    if state is None:
        switches = params.get("switches") or []
        if switches:
            first = switches[0]
            state = first.get("switch") if isinstance(first, dict) else getattr(first, "switch", None)
    return state == "on"


# Checking data quality, transforming it, and saving it to the database
def save_device_reading(device_obj, plug_data):
    # To avoid recording false zero readings in the event of a power or internet outage at the plug
    if not plug_data or not plug_data.get("online"):
     return None
    
    params = plug_data.get("params", {})
    raw_power = float(params.get("power") or 0.0)
    raw_voltage = float(params.get("voltage") or 0.0)
    raw_current = float(params.get("current") or 0.0)

    # eWeLink sends power in units of 0.01 W (cloud says 884 -> the app shows 8.84 W).
    power = raw_power / 100
    # If the voltage also arrives in hundredths (22810 = 228.10 V), so does the current.
    if raw_voltage > 1000:
        voltage, current = raw_voltage / 100, raw_current / 100
    else:
        voltage, current = raw_voltage, raw_current
    today_kwh = float(params.get("dayKwh") or 0.0)
    is_on = _is_switch_on(params)

    # Do not save impossible values (they would poison the AI data)
    if not (0 <= power <= MAX_POWER_W and 0 <= voltage <= MAX_VOLTAGE_V and 0 <= current <= MAX_CURRENT_A):
        print(f"Ignored impossible reading for {device_obj.name}: "
              f"power={power} W, voltage={voltage} V, current={current} A")
        return None

    return DeviceeReading.objects.create(
        device=device_obj,
        power=power,
        voltage=voltage,
        current=current,
        today_kwh=today_kwh,
        is_on=is_on
    )

# Fetch and save the latest smart plug reading for a single device (ex: manual refresh)
def sync_device_reading(device_obj):
    if not device_obj.smart_plug_id:
        return None
    plugs_map = asyncio.run(fetch_all_plugs_data())
    plug_data = plugs_map.get(device_obj.smart_plug_id)
    return save_device_reading(device_obj, plug_data)

# Sync the latest energy readings from eWeLink cloud for all configured devices in a single request
def sync_all_devices():
    devices = Device.objects.exclude(smart_plug_id__isnull=True).exclude(smart_plug_id="")
    if not devices.exists():
        return []

    plugs_map = asyncio.run(fetch_all_plugs_data())
    saved_readings = []
    for device_obj in devices:
        plug_data = plugs_map.get(device_obj.smart_plug_id)
        reading = save_device_reading(device_obj, plug_data)
        if reading:
            saved_readings.append(reading)
    return saved_readings