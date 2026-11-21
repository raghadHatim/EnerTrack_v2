"""
monitoring/notifications.py

Sends an e-mail when a new alert is created. It never raises: if the mail
cannot be sent, the alert is still saved and you get the reason back.
"""
import logging

from django.conf import settings
from django.core.mail import send_mail
from django.urls import reverse
from django.utils import timezone

log = logging.getLogger(__name__)


def alert_recipients(alert):
    """ALERT_EMAIL_TO from .env (comma-separated) if set, otherwise the device owner's e-mail."""
    extra = getattr(settings, "ALERT_EMAIL_TO", "") or ""
    if extra.strip():
        return [e.strip() for e in extra.split(",") if e.strip()]
    email = getattr(alert.device.user, "email", "") or ""
    return [email] if email else []


def send_alert_email(alert):
    """Returns (sent, info). `info` = recipients on success, the reason on failure."""
    recipients = alert_recipients(alert)
    if not recipients:
        return False, "no e-mail address for this user (set one on the account or ALERT_EMAIL_TO)"

    site = getattr(settings, "SITE_URL", "http://127.0.0.1:8000").rstrip("/")
    when = timezone.localtime(alert.created_at).strftime("%Y-%m-%d %H:%M")
    subject = f"[EnerTrack] {alert.severity.title()}: {alert.device.name}"
    body = (
        "EnerTrack alert\n"
        "\n"
        f"Device:   {alert.device.name}\n"
        f"Severity: {alert.severity.title()}\n"
        f"Time:     {when}\n"
        f"Details:  {alert.message}\n"
        "\n"
        f"Open the alerts page: {site}{reverse('alerts')}\n"
    )
    try:
        send_mail(subject, body, None, recipients)
    except Exception as e:
        log.warning("Alert e-mail failed: %s: %s", type(e).__name__, e)
        return False, f"{type(e).__name__}: {e}"
    return True, ", ".join(recipients)