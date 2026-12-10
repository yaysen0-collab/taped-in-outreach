"""Email finding + verification.

Primary: Hunter.io (Email Finder + Email Verifier).
Fallback (no key / no credits): local syntax + disposable + MX check -> status "local_ok",
which is treated as RISKY (needs allow_risky=yes) because MX alone does not prove a mailbox exists.

We deliberately do NOT do our own SMTP "RCPT TO" probing: from cloud/home IPs it is
blocked or rate-limited by most providers and can get your IP/domain flagged.
"""
from __future__ import annotations

import logging
import re
import time

import requests

from . import dns_checks

log = logging.getLogger("outreach")

EMAIL_RE = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+$")
DISPOSABLE = {
    "mailinator.com", "guerrillamail.com", "10minutemail.com", "tempmail.com", "yopmail.com",
    "trashmail.com", "sharklasers.com", "getnada.com", "temp-mail.org", "dispostable.com",
}


class HunterError(RuntimeError):
    pass


class Hunter:
    BASE = "https://api.hunter.io/v2"

    def __init__(self, api_key: str):
        self.key = api_key
        self.http = requests.Session()
        self.http.headers["User-Agent"] = "outreach-tool/1.0"

    def _get(self, path: str, params: dict, retries: int = 4) -> dict:
        for attempt in range(retries):
            r = self.http.get(f"{self.BASE}{path}", params={**params, "api_key": self.key}, timeout=30)
            if r.status_code == 202:  # verification still running on Hunter's side
                time.sleep(3 * (attempt + 1))
                continue
            if r.status_code == 429:
                time.sleep(2 ** attempt)
                continue
            if r.status_code >= 400:
                try:
                    errs = r.json().get("errors", [])
                    msg = "; ".join(e.get("details", "") for e in errs) or r.text[:200]
                except ValueError:
                    msg = r.text[:200]
                raise HunterError(f"Hunter {path} HTTP {r.status_code}: {msg}")
            return r.json().get("data", {})
        raise HunterError(f"Hunter {path}: gave up after {retries} retries")

    def account(self) -> dict:
        return self._get("/account", {})

    def find(self, domain: str, first_name: str, last_name: str) -> dict:
        d = self._get("/email-finder", {"domain": domain, "first_name": first_name, "last_name": last_name})
        ver = d.get("verification") or {}
        return {"email": d.get("email") or "", "score": d.get("score") or 0, "status": ver.get("status") or ""}

    def verify(self, email: str) -> dict:
        d = self._get("/email-verifier", {"email": email})
        return {"status": d.get("status") or "unknown", "result": d.get("result") or "", "score": d.get("score") or 0}


def clean_domain(value: str) -> str:
    v = value.strip().lower()
    v = re.sub(r"^https?://", "", v)
    v = v.split("/")[0]
    return v[4:] if v.startswith("www.") else v


def local_check(email: str) -> str:
    """invalid_syntax | disposable | no_mx | dns_unavailable | local_ok"""
    if not EMAIL_RE.match(email):
        return "invalid_syntax"
    domain = email.rsplit("@", 1)[1].lower()
    if domain in DISPOSABLE:
        return "disposable"
    if not dns_checks.dns_available():
        return "dns_unavailable"
    mx = dns_checks.mx_hosts(domain)
    if mx is None:
        return "dns_unavailable"
    return "local_ok" if mx else "no_mx"
