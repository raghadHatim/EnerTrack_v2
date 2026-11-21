"""
python manage.py runall

Starts EVERYTHING in one terminal:
  [web]   the website                      (runserver)
  [sync]  plug readings every 15 s         (sync_plugs --loop)
  [jobs]  daily totals + AI cycle checks   (run_jobs)

Press Ctrl+C once to stop all of them.
Options: --port 8000 --interval 15 --jobs-every 120 --no-web --no-sync --no-jobs --reload --verbose
Place in: monitoring/management/commands/runall.py
"""
import os
import signal
import subprocess
import sys
import threading
import time

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from devices.models import Device

QUIET_WEB = ("/devices/live/", "/static/", "favicon.ico")     # hidden unless --verbose (the page polls every 5 s)
MAX_RESTARTS = 5                                              # per 5 minutes, then everything stops


def say(prefix, text):
    line = f"{prefix} {text.rstrip()}\n"
    enc = sys.stdout.encoding or "utf-8"
    sys.stdout.write(line.encode(enc, "replace").decode(enc, "replace"))
    sys.stdout.flush()


class Worker:
    def __init__(self, name, args, quiet_words=()):
        self.name, self.args, self.quiet_words = name, args, quiet_words
        self.proc, self.restarts = None, []

    def start(self):
        env = dict(os.environ, PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8")
        flags = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
        self.proc = subprocess.Popen(self.args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env,
                                     text=True, encoding="utf-8", errors="replace", **flags)
        threading.Thread(target=self._pump, args=(self.proc,), daemon=True).start()

    def _pump(self, proc):
        for line in proc.stdout:
            if not any(w in line for w in self.quiet_words):
                say(f"[{self.name}]", line)

    def stop(self):
        if self.proc is None or self.proc.poll() is not None:
            return
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(self.proc.pid), "/T", "/F"], capture_output=True)
        else:
            try:
                os.killpg(self.proc.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        try:
            self.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.proc.kill()


class Command(BaseCommand):
    help = "Run the website, the plug sync and the background jobs together."

    def add_arguments(self, parser):
        parser.add_argument("--host", default="127.0.0.1")
        parser.add_argument("--port", type=int, default=8000)
        parser.add_argument("--interval", type=int, default=15, help="seconds between plug readings")
        parser.add_argument("--jobs-every", type=int, default=120, help="seconds between job rounds")
        parser.add_argument("--no-web", action="store_true")
        parser.add_argument("--no-sync", action="store_true")
        parser.add_argument("--no-jobs", action="store_true")
        parser.add_argument("--reload", action="store_true", help="auto-reload the website when code changes")
        parser.add_argument("--verbose", action="store_true", help="also show page-refresh and static-file requests")

    def preflight(self, opts):
        executor = MigrationExecutor(connection)
        if executor.migration_plan(executor.loader.graph.leaf_nodes()):
            raise CommandError("There are unapplied database migrations. Run:\n"
                               "  python manage.py makemigrations monitoring\n  python manage.py migrate")
        plugs = Device.objects.exclude(smart_plug_id__isnull=True).exclude(smart_plug_id="").count()
        try:
            from monitoring.management.commands.test_email import backend_name
            mail = "console (alerts are only printed, not e-mailed)" if "console" in backend_name() else "real SMTP"
        except Exception:
            mail = "unknown"
        self.stdout.write("EnerTrack is starting")
        if not opts["no_web"]:
            self.stdout.write(f"  Website : http://{opts['host']}:{opts['port']}/")
        if not opts["no_sync"]:
            note = "" if plugs else "  <-- no device has a smart plug ID yet, nothing to read"
            self.stdout.write(f"  Plugs   : {plugs} linked device(s), a reading every {opts['interval']} s{note}")
        if not opts["no_jobs"]:
            self.stdout.write(f"  Jobs    : daily totals + AI cycle check every {opts['jobs_every']} s")
        self.stdout.write(f"  E-mail  : {mail}")
        self.stdout.write("  Stop    : Ctrl+C\n")

    def handle(self, *args, **opts):
        self.preflight(opts)
        manage = os.path.abspath(sys.argv[0])
        base = [sys.executable, "-u", manage]
        workers = []
        if not opts["no_web"]:
            cmd = base + ["runserver", f"{opts['host']}:{opts['port']}"] + ([] if opts["reload"] else ["--noreload"])
            workers.append(Worker("web", cmd, () if opts["verbose"] else QUIET_WEB))
        if not opts["no_sync"]:
            workers.append(Worker("sync", base + ["sync_plugs", "--loop", "--interval", str(opts["interval"])]))
        if not opts["no_jobs"]:
            workers.append(Worker("jobs", base + ["run_jobs", "--every", str(opts["jobs_every"])]))
        if not workers:
            raise CommandError("Nothing to run (all parts were switched off).")

        try:                                                   # a plain "kill" should also stop the children
            signal.signal(signal.SIGTERM, lambda *a: (_ for _ in ()).throw(KeyboardInterrupt()))
        except (ValueError, AttributeError):
            pass

        for w in workers:
            w.start()
        try:
            while True:
                time.sleep(1)
                for w in workers:
                    if w.proc.poll() is None:
                        continue
                    now = time.time()
                    w.restarts = [t for t in w.restarts if now - t < 300]
                    if len(w.restarts) >= MAX_RESTARTS:
                        raise CommandError(f"[{w.name}] keeps stopping (exit code {w.proc.returncode}). "
                                           "Stopping everything. Read the lines above for the reason.")
                    w.restarts.append(now)
                    say(f"[{w.name}]", f"stopped (exit code {w.proc.returncode}), restarting in 3 s...")
                    time.sleep(3)
                    w.start()
        except KeyboardInterrupt:
            self.stdout.write("\nStopping...")
        finally:
            for w in workers:
                w.stop()
            self.stdout.write("EnerTrack stopped.")
