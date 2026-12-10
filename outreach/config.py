"""Settings loaded from .env (local) or environment variables (GitHub Actions)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import date, time
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

WEEKDAYS = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}


def _str(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def _bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "y", "on"}


def _int(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    return int(raw) if raw else default


def _list(name: str, default: str) -> list[str]:
    return [x.strip().lower() for x in _str(name, default).split(",") if x.strip()]


def _time(name: str, default: str) -> time:
    hh, mm = _str(name, default).split(":")
    return time(int(hh), int(mm))


@dataclass
class Settings:
    # Safety
    dry_run: bool = True
    require_approval: bool = True
    test_recipient: str = ""

    # Contact store
    store_backend: str = "csv"  # csv | sheets
    csv_path: Path = ROOT / "data" / "contacts.csv"
    sheet_id: str = ""
    sheet_tab: str = "Outreach"
    google_sa_file: str = ""
    google_sa_json_b64: str = ""

    # Finder / verifier
    hunter_api_key: str = ""
    hunter_min_score: int = 80
    allowed_statuses: list[str] = field(default_factory=lambda: ["valid"])
    risky_statuses: list[str] = field(default_factory=lambda: ["accept_all", "webmail", "unknown", "local_ok"])

    # Mailbox
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    imap_host: str = "imap.gmail.com"
    from_name: str = ""
    from_email: str = ""
    reply_to: str = ""

    # DNS / deliverability checks
    dkim_selector: str = "google"
    expected_spf_include: str = "_spf.google.com"

    # Scheduling
    sender_tz: str = "Europe/Istanbul"
    window_start: time = time(9, 0)
    window_end: time = time(10, 30)
    send_days: list[int] = field(default_factory=lambda: [0, 1, 2, 3, 4])
    default_template: str = "focus_question"

    # Limits
    max_per_day: int = 15
    max_per_run: int = 4
    max_per_domain_per_day: int = 1
    min_gap_seconds: int = 90
    max_gap_seconds: int = 240
    warmup_start: date | None = None
    warmup_ramp: list[int] = field(default_factory=lambda: [5, 8, 12, 15])

    # Follow-up
    followup_enabled: bool = True
    followup_after_business_days: int = 4
    followup_template: str = "followup"

    @property
    def sender_domain(self) -> str:
        return self.from_email.split("@")[-1].lower() if "@" in self.from_email else ""

    @classmethod
    def load(cls) -> "Settings":
        warm = _str("WARMUP_START_DATE")
        csv_path = _str("CSV_PATH", "data/contacts.csv")
        return cls(
            dry_run=_bool("DRY_RUN", True),
            require_approval=_bool("REQUIRE_APPROVAL", True),
            test_recipient=_str("TEST_RECIPIENT"),
            store_backend=_str("STORE_BACKEND", "csv").lower(),
            csv_path=(ROOT / csv_path) if not os.path.isabs(csv_path) else Path(csv_path),
            sheet_id=_str("SHEET_ID"),
            sheet_tab=_str("SHEET_TAB", "Outreach"),
            google_sa_file=_str("GOOGLE_SERVICE_ACCOUNT_FILE"),
            google_sa_json_b64=_str("GOOGLE_SERVICE_ACCOUNT_JSON_B64"),
            hunter_api_key=_str("HUNTER_API_KEY"),
            hunter_min_score=_int("HUNTER_MIN_SCORE", 80),
            allowed_statuses=_list("ALLOWED_VERIFY_STATUSES", "valid"),
            risky_statuses=_list("RISKY_VERIFY_STATUSES", "accept_all,webmail,unknown,local_ok"),
            smtp_host=_str("SMTP_HOST", "smtp.gmail.com"),
            smtp_port=_int("SMTP_PORT", 587),
            smtp_user=_str("SMTP_USER") or _str("FROM_EMAIL"),
            smtp_password=_str("SMTP_PASSWORD").replace(" ", ""),
            imap_host=_str("IMAP_HOST", "imap.gmail.com"),
            from_name=_str("FROM_NAME"),
            from_email=_str("FROM_EMAIL"),
            reply_to=_str("REPLY_TO"),
            dkim_selector=_str("DKIM_SELECTOR", "google"),
            expected_spf_include=_str("EXPECTED_SPF_INCLUDE", "_spf.google.com"),
            sender_tz=_str("SENDER_TZ", "Europe/Istanbul"),
            window_start=_time("SEND_WINDOW_START", "09:00"),
            window_end=_time("SEND_WINDOW_END", "10:30"),
            send_days=[WEEKDAYS[d] for d in _list("SEND_DAYS", "mon,tue,wed,thu,fri")],
            default_template=_str("DEFAULT_TEMPLATE", "focus_question"),
            max_per_day=_int("MAX_PER_DAY", 15),
            max_per_run=_int("MAX_PER_RUN", 4),
            max_per_domain_per_day=_int("MAX_PER_DOMAIN_PER_DAY", 1),
            min_gap_seconds=_int("MIN_GAP_SECONDS", 90),
            max_gap_seconds=_int("MAX_GAP_SECONDS", 240),
            warmup_start=date.fromisoformat(warm) if warm else None,
            warmup_ramp=[int(x) for x in _list("WARMUP_RAMP", "5,8,12,15")],
            followup_enabled=_bool("FOLLOWUP_ENABLED", True),
            followup_after_business_days=_int("FOLLOWUP_AFTER_BUSINESS_DAYS", 4),
            followup_template=_str("FOLLOWUP_TEMPLATE", "followup"),
        )
