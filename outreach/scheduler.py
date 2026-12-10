"""Recipient-local-time scheduling.

Each contact gets a stable, pseudo-random target minute inside the local window
(e.g. 09:00-10:30) so emails don't all land at exactly 09:00 and look automated.
A run sends a contact if: local weekday is allowed, local time >= target and < window end.
"""
from __future__ import annotations

import hashlib
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .config import Settings

TZ_ALIASES = {
    "est": "America/New_York", "edt": "America/New_York", "et": "America/New_York",
    "eastern": "America/New_York", "new york": "America/New_York", "nyc": "America/New_York",
    "cst": "America/Chicago", "cdt": "America/Chicago", "ct": "America/Chicago",
    "mst": "America/Denver", "mdt": "America/Denver", "mt": "America/Denver",
    "pst": "America/Los_Angeles", "pdt": "America/Los_Angeles", "pt": "America/Los_Angeles",
    "pacific": "America/Los_Angeles", "sf": "America/Los_Angeles", "la": "America/Los_Angeles",
    "cet": "Europe/Madrid", "cest": "Europe/Madrid", "spain": "Europe/Madrid", "madrid": "Europe/Madrid",
    "barcelona": "Europe/Madrid", "gmt": "Europe/London", "bst": "Europe/London", "uk": "Europe/London",
    "london": "Europe/London", "aedt": "Australia/Sydney", "aest": "Australia/Sydney",
    "sydney": "Australia/Sydney", "melbourne": "Australia/Melbourne", "trt": "Europe/Istanbul",
    "istanbul": "Europe/Istanbul",
}
# Single-timezone countries only. US/CA/AU/BR etc. need an explicit timezone.
COUNTRY_TZ = {
    "es": "Europe/Madrid", "spain": "Europe/Madrid", "gb": "Europe/London", "uk": "Europe/London",
    "ie": "Europe/Dublin", "de": "Europe/Berlin", "fr": "Europe/Paris", "it": "Europe/Rome",
    "nl": "Europe/Amsterdam", "pt": "Europe/Lisbon", "se": "Europe/Stockholm", "ch": "Europe/Zurich",
    "tr": "Europe/Istanbul", "turkey": "Europe/Istanbul", "türkiye": "Europe/Istanbul",
    "ae": "Asia/Dubai", "sg": "Asia/Singapore", "in": "Asia/Kolkata", "nz": "Pacific/Auckland",
}


def resolve_tz(value: str, country: str = "") -> ZoneInfo | None:
    v = (value or "").strip()
    if v:
        name = TZ_ALIASES.get(v.lower(), v)
        try:
            return ZoneInfo(name)
        except (ZoneInfoNotFoundError, ValueError):
            return None
    c = (country or "").strip().lower()
    return ZoneInfo(COUNTRY_TZ[c]) if c in COUNTRY_TZ else None


def _window(s: Settings, d: date, tz: ZoneInfo) -> tuple[datetime, datetime]:
    return datetime.combine(d, s.window_start, tz), datetime.combine(d, s.window_end, tz)


def target_time(s: Settings, d: date, tz: ZoneInfo, key: str) -> datetime:
    """Stable target within the first 70% of the window, leaving slack for late cron runs."""
    start, end = _window(s, d, tz)
    span = int((end - start).total_seconds() // 60 * 0.7)
    h = int(hashlib.sha256(f"{key}|{d.isoformat()}".encode()).hexdigest(), 16)
    return start + timedelta(minutes=h % max(span, 1))


def is_due(s: Settings, now_utc: datetime, tz: ZoneInfo, key: str) -> tuple[bool, str]:
    local = now_utc.astimezone(tz)
    if local.weekday() not in s.send_days:
        return False, f"local {local:%a %H:%M} not a send day"
    start, end = _window(s, local.date(), tz)
    if local >= end:
        return False, f"local {local:%H:%M} after window"
    tgt = target_time(s, local.date(), tz, key)
    if local < tgt:
        return False, f"local {local:%H:%M}, target {tgt:%H:%M}"
    return True, f"local {local:%a %H:%M} (target {tgt:%H:%M})"


def next_slot(s: Settings, now_utc: datetime, tz: ZoneInfo, key: str, not_before: datetime | None = None) -> datetime:
    """Next datetime this contact would be sent (for previews)."""
    floor = max(now_utc, not_before or now_utc)
    local = floor.astimezone(tz)
    for i in range(0, 15):
        d = local.date() + timedelta(days=i)
        if d.weekday() not in s.send_days:
            continue
        tgt = target_time(s, d, tz, key)
        _, end = _window(s, d, tz)
        if tgt >= local:
            return tgt
        if local < end:
            return local  # already inside today's window, past target
    raise RuntimeError("no slot in 15 days (check SEND_DAYS)")


def add_business_days(d: date, n: int) -> date:
    while n > 0:
        d += timedelta(days=1)
        if d.weekday() < 5:
            n -= 1
    return d


def parse_iso(v: str) -> datetime | None:
    if not v:
        return None
    try:
        return datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        return None


def warmup_cap(s: Settings, today: date) -> int:
    if not s.warmup_start or not s.warmup_ramp:
        return s.max_per_day
    week = max(0, (today - s.warmup_start).days // 7)
    return min(s.max_per_day, s.warmup_ramp[min(week, len(s.warmup_ramp) - 1)])


