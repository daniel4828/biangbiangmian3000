"""Plain SMTP sender shared by the review reminder (#701) and, until it is
removed, the podcast/knowledge notifications. Moved out of podcast.py (#1748)
so the learning core no longer imports the discontinued podcast module."""

from __future__ import annotations

import logging
import os
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

import database

logger = logging.getLogger(__name__)


def _recipient() -> str:
    """Env NOTIFY_EMAIL_TO first, then the legacy podcast_config 'email_to'
    (read through getattr so this keeps working once that function is gone).
    Empty string if nothing is configured."""
    to_addr = (os.environ.get("NOTIFY_EMAIL_TO") or "").strip()
    if to_addr:
        return to_addr
    get_cfg = getattr(database, "get_podcast_config", None)
    if get_cfg is not None:
        return (get_cfg().get("email_to") or "").strip()
    return ""


def send_mail(subject: str, body_html: str, *, context: str = "mail") -> bool:
    """Send one HTML mail to the configured recipient. Returns True if sent,
    False if skipped because SMTP or the recipient isn't configured — skipping
    is not an error, callers just don't record a send. `context` only labels
    the log line.

    Shared by the podcast/knowledge notifications and the review reminder
    (#701) so there is one place that knows how this mailbox is reached."""
    host = os.environ.get("SMTP_HOST")
    username = os.environ.get("SMTP_USERNAME")
    password = os.environ.get("SMTP_PASSWORD")
    from_addr = os.environ.get("SMTP_FROM") or username
    if not host or not username or not password or not from_addr:
        logger.info("mailer: SMTP not configured, skipping email for %s", context)
        return False

    port = int(os.environ.get("SMTP_PORT", "587"))
    to_addr = _recipient()
    if not to_addr:
        logger.warning(
            "mailer: no recipient configured (set NOTIFY_EMAIL_TO), skipping email for %s",
            context)
        return False

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = from_addr
    msg["To"] = to_addr
    msg.attach(MIMEText(body_html, "html", "utf-8"))

    with smtplib.SMTP(host, port, timeout=30) as server:
        server.starttls()
        server.login(username, password)
        server.sendmail(from_addr, [to_addr], msg.as_string())

    logger.info("mailer: email sent for %s", context)
    return True
