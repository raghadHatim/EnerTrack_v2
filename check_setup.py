"""
EnerTrack health check.  Put this file next to manage.py and run:

    python check_setup.py

It does not change anything. It only reports what works and what is missing.
"""
import csv
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

problems = []


def report(ok, text, hint=""):
    print(("[ OK ] " if ok else "[FAIL] ") + text)
    if not ok:
        problems.append(text)
        if hint:
            print("       -> " + hint)
    return ok


def section(title):
    print("\n=== " + title + " ===")


# 1) files --------------------------------------------------------------------
section("1. Files")
for rel, hint in [
    ("analysis/__init__.py", "create an empty file"),
    ("analysis/ml/__init__.py", "create an empty file"),
    ("analysis/ml/detector.py", "copy detector.py here"),
    ("analysis/ml/enertrack_model.json", "copy enertrack_model.json here"),
    ("monitoring/management/__init__.py", "create an empty file"),
    ("monitoring/management/commands/__init__.py", "create an empty file"),
    ("monitoring/management/commands/check_cycles.py", "copy check_cycles.py here"),
    ("monitoring/management/commands/sync_plugs.py", "your friend's sync_plugs.py"),
    (".env", "needs EWELINK_EMAIL / EWELINK_PASSWORD / EWELINK_REGION"),
]:
    report((ROOT / rel).exists(), rel, hint)

gi = ROOT / ".gitignore"
report(gi.exists() and ".env" in gi.read_text(errors="ignore").split(),
       ".env is listed in .gitignore (keeps your password out of GitHub)",
       "add a line containing just  .env  to .gitignore")

# 2) libraries ----------------------------------------------------------------
section("2. Libraries")
for mod in ["django", "numpy", "dotenv", "aiohttp"]:
    try:
        __import__(mod)
        report(True, mod)
    except Exception as e:
        report(False, mod, f"{type(e).__name__}: {e}")

# 3) database -----------------------------------------------------------------
section("3. Database")
try:
    import django
    django.setup()
    from devices.models import Device
    from monitoring.models import Alert, DeviceeReading

    report(Device.objects.exists(), f"devices in DB: {Device.objects.count()}",
           "add the dishwasher device (smart_plug_id = your plug ID)")
    for d in Device.objects.all()[:5]:
        print(f"       device #{d.pk}: {d.name} | plug: {getattr(d, 'smart_plug_id', None)}")
    n = DeviceeReading.objects.count()
    report(n > 0, f"readings in DB: {n}", "run: python manage.py sync_plugs")
    last = DeviceeReading.objects.order_by("-recorded_at").first()
    if last:
        print(f"       latest reading: {last.power} W at {last.recorded_at:%Y-%m-%d %H:%M:%S}")
    print(f"       alerts in DB: {Alert.objects.count()}")
except Exception as e:
    report(False, "Django / database", f"{type(e).__name__}: {e}")

# 4) AI model -----------------------------------------------------------------
section("4. AI model")
try:
    from analysis.ml.detector import check_cycle

    csv_path = ROOT / "enertrack_clean_10s.csv"
    if not csv_path.exists():
        report(False, "enertrack_clean_10s.csv in the project root", "copy it next to manage.py")
    else:
        power = [float(r["power_w"]) for r in csv.DictReader(open(csv_path))]
        good = check_cycle(power)
        report(not good["is_fault"], f"real cycle is judged normal ({good['energy_kwh']} kWh)")
        bad = check_cycle([80.0 if p > 400 else p for p in power])
        report(bad["is_fault"] and bad["fault_type"] == "heater_fail",
               f"cycle without heating is flagged (type: {bad['fault_type']})")
except Exception as e:
    report(False, "AI model (detector)", f"{type(e).__name__}: {e}")

# summary ---------------------------------------------------------------------
print("\n" + "=" * 40)
if problems:
    print(f"{len(problems)} problem(s) found. Send me this whole output.")
else:
    print("Everything checked is OK.")
