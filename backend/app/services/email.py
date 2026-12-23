"""Email port. `log` (development: prints the message) and `smtp` (real delivery) implementations."""
import asyncio
import logging
import smtplib
import ssl
from email.message import EmailMessage
from typing import Protocol

from app.core.config import Settings, get_settings

log = logging.getLogger("email")


class EmailSender(Protocol):
    async def send(self, to: str, subject: str, body: str) -> None: ...


class LogEmailSender:
    """Development only: the message body (which carries one-time tokens) goes to the log. Refused in production."""

    async def send(self, to: str, subject: str, body: str) -> None:
        log.warning("DEV EMAIL to=%s subject=%s body=%s", to, subject, body)


class SmtpEmailSender:
    """Delivers through an SMTP relay (STARTTLS or implicit TLS, optional login).

    Delivery failures are logged (never the body, which holds tokens) and swallowed: raising would make "forgot password" answer
    differently for known and unknown addresses, and would fail a sign-up because of a mail outage.
    """

    def __init__(self, s: Settings):
        self.s = s

    def _deliver(self, to: str, subject: str, body: str) -> None:
        msg = EmailMessage()  # raises on CR/LF in headers, so a hostile address or subject cannot inject headers
        msg["From"], msg["To"], msg["Subject"] = self.s.email_from, to, subject
        msg.set_content(body)
        ctx = ssl.create_default_context()
        if self.s.smtp_ssl:
            client: smtplib.SMTP = smtplib.SMTP_SSL(self.s.smtp_host, self.s.smtp_port, timeout=10, context=ctx)
        else:
            client = smtplib.SMTP(self.s.smtp_host, self.s.smtp_port, timeout=10)
        with client:
            if self.s.smtp_starttls and not self.s.smtp_ssl:
                client.starttls(context=ctx)
            if self.s.smtp_user:
                client.login(self.s.smtp_user, self.s.smtp_password or "")
            client.send_message(msg)

    async def send(self, to: str, subject: str, body: str) -> None:
        try:
            await asyncio.to_thread(self._deliver, to, subject, body)
        except Exception as e:  # noqa: BLE001 - deliberately uniform, see class docstring
            log.error("email delivery failed subject=%r error=%s", subject, type(e).__name__)


_sender: EmailSender | None = None


def get_email_sender() -> EmailSender:
    global _sender
    if _sender is None:
        s = get_settings()
        _sender = SmtpEmailSender(s) if s.email_backend == "smtp" else LogEmailSender()
    return _sender


def set_email_sender(s: EmailSender | None) -> None:
    global _sender
    _sender = s
