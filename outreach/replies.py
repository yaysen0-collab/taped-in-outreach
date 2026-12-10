"""Reply + bounce detection over IMAP (same mailbox/app password as SMTP).

- A message FROM the contact after we emailed them -> status "replied" (stops follow-ups).
- A bounce (mailer-daemon / postmaster) mentioning the contact's address -> "bounced".
"""
from __future__ import annotations

import imaplib
import logging
from datetime import datetime

from .config import Settings

log = logging.getLogger("outreach")

BOUNCE_SENDERS = ("mailer-daemon", "postmaster")


def _since(dt: datetime) -> str:
    return dt.strftime("%d-%b-%Y")


class ReplyChecker:
    def __init__(self, s: Settings):
        self.s = s
        self.imap: imaplib.IMAP4_SSL | None = None

    def __enter__(self) -> "ReplyChecker":
        self.imap = imaplib.IMAP4_SSL(self.s.imap_host, 993)
        self.imap.login(self.s.smtp_user, self.s.smtp_password)
        # Gmail: "[Gmail]/All Mail" catches replies that filters/labels moved out of INBOX
        ok, _ = self.imap.select('"[Gmail]/All Mail"', readonly=True)
        if ok != "OK":
            self.imap.select("INBOX", readonly=True)
        return self

    def _search(self, *criteria: str) -> list[bytes]:
        assert self.imap is not None
        ok, data = self.imap.search(None, *criteria)
        return data[0].split() if ok == "OK" and data and data[0] else []

    def has_reply(self, email: str, since: datetime) -> bool:
        return bool(self._search("FROM", f'"{email}"', "SINCE", _since(since)))

    def has_bounce(self, email: str, since: datetime) -> bool:
        for sender in BOUNCE_SENDERS:
            if self._search("FROM", f'"{sender}"', "SINCE", _since(since), "TEXT", f'"{email}"'):
                return True
        return False

    def __exit__(self, *exc) -> None:
        if self.imap:
            try:
                self.imap.logout()
            except Exception:
                pass
