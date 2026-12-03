"""Small SMTP adapter for transactional account emails."""

from __future__ import annotations

import smtplib
from email.message import EmailMessage

from app.core.config import settings


def email_is_configured() -> bool:
    return bool(settings.smtp_host and settings.smtp_from_email)


def send_faculty_credentials(*, recipient: str, name: str, username: str, password: str) -> None:
    if not email_is_configured():
        raise RuntimeError("SMTP email is not configured")

    message = EmailMessage()
    message["From"] = settings.smtp_from_email
    message["To"] = recipient
    message["Subject"] = "Your faculty timetable account"
    message.set_content(
        f"Hello {name},\n\n"
        "A faculty account has been created for you.\n\n"
        f"Username: {username}\n"
        f"Temporary password: {password}\n\n"
        "Please sign in and change this password immediately.\n"
    )

    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20) as server:
        if settings.smtp_use_tls:
            server.starttls()
        if settings.smtp_username:
            server.login(settings.smtp_username, settings.smtp_password or "")
        server.send_message(message)
