"""Output redaction for public CI logs (REDACT_OUTPUT=true).

On a public GitHub repo anyone can read Actions logs, so contacts' names, email
addresses and email bodies must never be printed there.
"""
from __future__ import annotations

import os
import re

EMAIL = re.compile(r"([A-Za-z0-9._%+-])[A-Za-z0-9._%+-]*@([A-Za-z0-9-])[A-Za-z0-9.-]*\.([A-Za-z]{2,})")
ENABLED = os.getenv("REDACT_OUTPUT", "").strip().lower() in {"1", "true", "yes", "on"}


def redact(text: str) -> str:
    return EMAIL.sub(lambda m: f"{m[1]}***@{m[2]}***.{m[3]}", text)


class RedactingStream:
    """Wraps sys.stdout so print() and log handlers can never leak an address."""

    def __init__(self, stream):
        self._stream = stream

    def write(self, text: str) -> int:
        return self._stream.write(redact(text))

    def flush(self) -> None:
        self._stream.flush()

    def __getattr__(self, name):
        return getattr(self._stream, name)
