"""Contact store: Google Sheets (production) or CSV (local tests), same interface.

Header matching is forgiving ("First Name" == "first_name"). Missing columns are
appended at the END of the header row; existing columns are never moved or renamed.
"""
from __future__ import annotations

import base64
import csv
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from .config import Settings

COLUMNS = [
    "first_name", "last_name", "title", "greeting", "company", "domain", "role", "email",
    "timezone", "country", "template", "personal_line",
    "approved", "allow_risky",
    "status", "verify_status", "verify_score", "email_source",
    "sent_at", "subject", "message_id",
    "followup_sent_at", "replied_at", "last_error", "notes", "updated_at",
]

# Pipeline statuses
NEW, VERIFIED, RISKY, INVALID, NEEDS_EMAIL = "new", "verified", "risky", "invalid", "needs_email"
SENT, FOLLOWED_UP, REPLIED, BOUNCED, DNC, ERROR = "sent", "followed_up", "replied", "bounced", "do_not_contact", "error"
FINAL_STATUSES = {REPLIED, BOUNCED, DNC, INVALID}

ALIASES = {
    "e_mail": "email", "email_address": "email", "mail": "email",
    "first": "first_name", "firstname": "first_name", "ad": "first_name",
    "last": "last_name", "lastname": "last_name", "soyad": "last_name",
    "company_name": "company", "brand": "company", "sirket": "company",
    "website": "domain", "tz": "timezone", "time_zone": "timezone",
    "personalization": "personal_line", "icebreaker": "personal_line",
    "unvan": "title", "hitap": "greeting", "salutation": "greeting",
}


def norm(header: str) -> str:
    key = re.sub(r"[^a-z0-9]+", "_", header.strip().lower()).strip("_")
    return ALIASES.get(key, key)


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def truthy(v: str) -> bool:
    return str(v).strip().lower() in {"1", "true", "yes", "y", "x", "evet", "✓", "ok"}


class Row(dict):
    """A contact row. `row.idx` = 0-based data row index."""

    def __init__(self, idx: int, data: dict):
        super().__init__(data)
        self.idx = idx

    def get(self, key, default=""):  # type: ignore[override]
        v = super().get(key, default)
        return default if v is None else str(v).strip()

    @property
    def label(self) -> str:
        from . import redact
        if redact.ENABLED:
            return f"row {self.idx + 2}"  # public logs: no names, no addresses
        name = f"{self.get('first_name')} {self.get('last_name')}".strip()
        return f"#{self.idx + 2} {name or '?'} <{self.get('email') or self.get('domain') or '-'}>"


class BaseStore:
    headers: list[str]  # actual header texts as in the source
    keymap: dict[str, int]  # normalized key -> column index

    def rows(self) -> list[Row]:
        raise NotImplementedError

    def update(self, row: Row, changes: dict) -> None:
        raise NotImplementedError

    def flush(self) -> None:
        pass

    def _index_headers(self, headers: list[str]) -> None:
        self.headers = headers
        self.keymap = {}
        for i, h in enumerate(headers):
            k = norm(h)
            if k and k not in self.keymap:
                self.keymap[k] = i

    def missing_columns(self) -> list[str]:
        return [c for c in COLUMNS if c not in self.keymap]


class CsvStore(BaseStore):
    def __init__(self, path: Path):
        self.path = path
        if not path.exists():
            raise FileNotFoundError(f"{path} not found. Copy data/contacts.sample.csv to start.")
        with path.open(newline="", encoding="utf-8") as f:
            data = list(csv.reader(f))
        self._index_headers(data[0] if data else [])
        self._data = data[1:]
        for c in self.missing_columns():
            self.headers.append(c)
            self.keymap[c] = len(self.headers) - 1
        self._dirty = False

    def rows(self) -> list[Row]:
        out = []
        for i, r in enumerate(self._data):
            if not any(cell.strip() for cell in r):
                continue
            out.append(Row(i, {k: (r[j] if j < len(r) else "") for k, j in self.keymap.items()}))
        return out

    def update(self, row: Row, changes: dict) -> None:
        changes = {**changes, "updated_at": now_iso()}
        line = self._data[row.idx]
        line.extend([""] * (len(self.headers) - len(line)))
        for k, v in changes.items():
            line[self.keymap[k]] = "" if v is None else str(v)
            row[k] = "" if v is None else str(v)
        self._dirty = True
        self.flush()  # write immediately so a crash never loses a "sent" mark

    def flush(self) -> None:
        if not self._dirty:
            return
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, suffix=".tmp")
        with os.fdopen(fd, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(self.headers)
            w.writerows(self._data)
        os.replace(tmp, self.path)
        self._dirty = False


class SheetsStore(BaseStore):
    def __init__(self, s: Settings, create_columns: bool = True):
        import gspread
        from gspread.utils import rowcol_to_a1

        self._a1 = rowcol_to_a1
        if s.google_sa_json_b64:
            info = json.loads(base64.b64decode(s.google_sa_json_b64))
            gc = gspread.service_account_from_dict(info)
        elif s.google_sa_file:
            gc = gspread.service_account(filename=s.google_sa_file)
        else:
            # Cloud Run / Cloud Shell: the job's own service account (no key file needed)
            import google.auth

            creds, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/spreadsheets"])
            gc = gspread.authorize(creds)
        if not s.sheet_id:
            raise RuntimeError("SHEET_ID is empty")
        sh = gc.open_by_key(s.sheet_id)
        try:
            self.ws = sh.worksheet(s.sheet_tab)
        except gspread.WorksheetNotFound:
            self.ws = sh.add_worksheet(s.sheet_tab, rows=200, cols=len(COLUMNS))
        values = self.ws.get_all_values()
        self._index_headers(values[0] if values else [])
        self._data = values[1:]
        missing = self.missing_columns()
        if missing and create_columns:
            new_headers = self.headers + missing
            if self.ws.col_count < len(new_headers):
                self.ws.add_cols(len(new_headers) - self.ws.col_count)
            self.ws.update(range_name=f"A1:{self._a1(1, len(new_headers))}", values=[new_headers])
            self._index_headers(new_headers)

    def rows(self) -> list[Row]:
        out = []
        for i, r in enumerate(self._data):
            if not any(cell.strip() for cell in r):
                continue
            out.append(Row(i, {k: (r[j] if j < len(r) else "") for k, j in self.keymap.items()}))
        return out

    def update(self, row: Row, changes: dict) -> None:
        changes = {**changes, "updated_at": now_iso()}
        sheet_row = row.idx + 2
        batch = []
        for k, v in changes.items():
            col = self.keymap[k] + 1
            batch.append({"range": self._a1(sheet_row, col), "values": [["" if v is None else str(v)]]})
            row[k] = "" if v is None else str(v)
        self.ws.batch_update(batch, value_input_option="RAW")


def open_store(s: Settings) -> BaseStore:
    if s.store_backend == "sheets":
        return SheetsStore(s)
    return CsvStore(s.csv_path)
