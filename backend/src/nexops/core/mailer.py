"""Outgoing email. Without SMTP settings, messages go to the labelled development mailbox
(files under ``DEV_MAILBOX_DIR``) instead of pretending to be delivered."""

from __future__ import annotations

import smtplib
import ssl
import uuid
from datetime import UTC, datetime
from email.message import EmailMessage
from pathlib import Path

import structlog

from nexops.core.config import Settings, get_settings

log = structlog.get_logger(__name__)


def send_email(to: str, subject: str, body: str, settings: Settings | None = None) -> str:
    """Send an email; returns ``"smtp"`` or ``"dev_mailbox"`` to say where it went."""
    settings = settings or get_settings()
    msg = EmailMessage()
    msg["From"] = settings.smtp_from
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)

    if settings.smtp_host:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as smtp:
            smtp.starttls(context=ssl.create_default_context())
            if settings.smtp_username and settings.smtp_password:
                smtp.login(settings.smtp_username, settings.smtp_password.get_secret_value())
            smtp.send_message(msg)
        log.info("email_sent", channel="smtp", subject=subject)
        return "smtp"

    mailbox = Path(settings.dev_mailbox_dir)
    mailbox.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
    path = mailbox / f"{stamp}-{uuid.uuid4().hex[:8]}.eml"
    header = (
        "X-PraganyaDesk-Notice: DEV MAILBOX - SMTP is not configured; this email was not sent.\n"
    )
    path.write_text(header + msg.as_string(), encoding="utf-8")
    log.info("email_written_to_dev_mailbox", path=str(path), subject=subject)
    return "dev_mailbox"
