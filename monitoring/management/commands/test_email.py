"""
python manage.py test_email --to you@example.com

Sends one test message with the project's e-mail settings, so you can check
them before relying on alert e-mails.
Works with Django 6.1+ (MAILERS setting) and older versions (EMAIL_* settings).
Place in: monitoring/management/commands/test_email.py
"""
from django.conf import settings
from django.core.mail import send_mail
from django.core.management.base import BaseCommand, CommandError

SMTP = "django.core.mail.backends.smtp.EmailBackend"


def backend_name():
    mailers = getattr(settings, "MAILERS", None)          # Django 6.1+
    if mailers is not None:
        return mailers.get("default", {}).get("BACKEND", SMTP)
    return getattr(settings, "EMAIL_BACKEND", SMTP)       # older Django


class Command(BaseCommand):
    help = "Send a test e-mail using the project's e-mail settings."

    def add_arguments(self, parser):
        parser.add_argument("--to", required=True, help="address that receives the test message")

    def handle(self, *args, **opts):
        backend = backend_name()
        self.stdout.write(f"E-mail backend: {backend}")
        try:
            send_mail("[EnerTrack] Test e-mail",
                      "If you can read this, EnerTrack can send e-mails.",
                      None, [opts["to"]])
        except Exception as e:
            hint = ""
            if "534" in str(e) or "535" in str(e) or "Authentication" in type(e).__name__:
                hint = "\nGmail rejected the login: use a 16-character App Password (not your normal password) as EMAIL_HOST_PASSWORD."
            raise CommandError(f"{type(e).__name__}: {e}{hint}")
        if "console" in backend:
            self.stdout.write(self.style.WARNING(
                "Console backend: the e-mail was only printed above, not sent. "
                "Put EMAIL_HOST_USER and EMAIL_HOST_PASSWORD in .env to really send."))
        else:
            self.stdout.write(self.style.SUCCESS(f"Sent to {opts['to']}. Check the inbox (and Spam)."))