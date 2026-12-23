"""SMTP delivery against a real (local) SMTP server, including the flows that depend on it."""
import logging
import socket
from email import message_from_bytes

import pytest
from aiosmtpd.controller import Controller

from app.core.config import Settings
from app.services.email import SmtpEmailSender, set_email_sender
from tests.conftest import PASSWORD, register_verified


class Inbox:
    def __init__(self):
        self.messages = []

    async def handle_DATA(self, server, session, envelope):
        self.messages.append((envelope.mail_from, envelope.rcpt_tos, message_from_bytes(envelope.content)))
        return "250 OK"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def settings(port: int, **kw) -> Settings:
    return Settings(_env_file=None, database_url="postgresql+asyncpg://u:p@h/d", jwt_secret="x" * 40, encryption_key="y" * 44,
                    email_backend="smtp", smtp_host="127.0.0.1", smtp_port=port, smtp_starttls=False, email_from="App <app@example.com>", **kw)


@pytest.fixture
def smtp():
    inbox, port = Inbox(), free_port()
    ctl = Controller(inbox, hostname="127.0.0.1", port=port)
    ctl.start()
    yield inbox, port
    ctl.stop()
    set_email_sender(None)


async def test_message_is_delivered_with_the_right_headers_and_body(smtp):
    inbox, port = smtp
    await SmtpEmailSender(settings(port)).send("bob@example.com", "Verify your email", "Use this token: abc123")
    assert len(inbox.messages) == 1
    sender, rcpts, msg = inbox.messages[0]
    assert sender == "app@example.com" and rcpts == ["bob@example.com"]
    assert msg["Subject"] == "Verify your email" and msg["From"] == "App <app@example.com>" and msg["To"] == "bob@example.com"
    assert "Use this token: abc123" in msg.get_payload(decode=True).decode()


async def test_header_injection_is_refused_not_delivered(smtp, caplog):
    inbox, port = smtp
    s = SmtpEmailSender(settings(port))
    await s.send("bob@example.com", "Hi\r\nBcc: victim@example.com", "body")
    await s.send("bob@example.com\r\nBcc: victim@example.com", "Hi", "body")
    assert inbox.messages == []


async def test_a_mail_outage_is_logged_without_the_body_and_never_raises(caplog):
    caplog.set_level(logging.ERROR, logger="email")
    await SmtpEmailSender(settings(free_port())).send("bob@example.com", "Reset your password", "SECRET-TOKEN-123")  # nothing listens
    assert any("email delivery failed" in r.message for r in caplog.records)
    assert "SECRET-TOKEN-123" not in caplog.text and "bob@example.com" not in caplog.text


async def test_forgot_password_sends_a_real_email_and_answers_the_same_for_unknown_addresses(client, mail, smtp):
    inbox, port = smtp
    await register_verified(client, mail, "ann@example.com", "Org")
    set_email_sender(SmtpEmailSender(settings(port)))
    known = await client.post("/auth/forgot-password", json={"email": "ann@example.com"})
    unknown = await client.post("/auth/forgot-password", json={"email": "nobody@example.com"})
    assert known.status_code == unknown.status_code and known.json() == unknown.json()
    assert [m[1] for m in inbox.messages] == [["ann@example.com"]]  # only the real account got mail
    body = inbox.messages[0][2].get_payload(decode=True).decode()
    assert "/reset-password?token=" in body  # the mail carries a clickable link
    token = body.rsplit("token=", 1)[1].strip()
    new_password = "An0therStr0ngPass!"
    assert (await client.post("/auth/reset-password", json={"token": token, "new_password": new_password})).status_code == 200
    assert (await client.post("/auth/login", json={"email": "ann@example.com", "password": new_password})).status_code == 200
    assert (await client.post("/auth/login", json={"email": "ann@example.com", "password": PASSWORD})).status_code == 401
