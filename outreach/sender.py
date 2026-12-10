"""Building and sending plain-text messages through the real mailbox (SMTP)."""
from __future__ import annotations

import logging
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid

from .config import Settings

log = logging.getLogger("outreach")


def build_message(s: Settings, to: str, subject: str, body: str, in_reply_to: str = "") -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = formataddr((s.from_name, s.from_email)) if s.from_name else s.from_email
    msg["To"] = to
    msg["Subject"] = subject
    msg["Date"] = formatdate(localtime=False)
    msg["Message-ID"] = make_msgid(domain=s.sender_domain or None)
    if s.reply_to:
        msg["Reply-To"] = s.reply_to
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
        msg["References"] = in_reply_to
    # Plain text only: no HTML part, no tracking pixel, no attachments, no List-Unsubscribe
    # (bulk-mail headers make a 1:1 email look like a campaign).
    msg.set_content(body, subtype="plain", charset="utf-8")
    return msg


class SmtpSender:
    def __init__(self, s: Settings):
        self.s = s
        self.conn: smtplib.SMTP | None = None

    def __enter__(self) -> "SmtpSender":
        ctx = ssl.create_default_context()
        if self.s.smtp_port == 465:
            self.conn = smtplib.SMTP_SSL(self.s.smtp_host, 465, context=ctx, timeout=30)
        else:
            self.conn = smtplib.SMTP(self.s.smtp_host, self.s.smtp_port, timeout=30)
            self.conn.ehlo()
            self.conn.starttls(context=ctx)
            self.conn.ehlo()
        self.conn.login(self.s.smtp_user, self.s.smtp_password)
        return self

    def send(self, msg: EmailMessage) -> None:
        assert self.conn is not None
        refused = self.conn.send_message(msg)
        if refused:
            raise smtplib.SMTPRecipientsRefused(refused)

    def __exit__(self, *exc) -> None:
        if self.conn:
            try:
                self.conn.quit()
            except Exception:
                pass


class DryRunSender:
    """Same interface; prints instead of sending."""

    def __init__(self, s: Settings):
        self.s = s

    def __enter__(self) -> "DryRunSender":
        return self

    def send(self, msg: EmailMessage) -> None:
        bar = "-" * 72
        print(f"{bar}\n[DRY-RUN] would send\nFrom: {msg['From']}\nTo: {msg['To']}\nSubject: {msg['Subject']}")
        if msg["In-Reply-To"]:
            print(f"In-Reply-To: {msg['In-Reply-To']}")
        from . import redact
        body = "(body hidden: REDACT_OUTPUT=true)" if redact.ENABLED else msg.get_content().rstrip()
        print(f"\n{body}\n{bar}")

    def __exit__(self, *exc) -> None:
        pass
