import argparse
import csv
import shutil
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from outreach import cli, scheduler, templates
from outreach.config import ROOT, Settings

SAMPLE = ROOT / "data" / "contacts.sample.csv"


def settings(tmp_path: Path, **kw) -> Settings:
    csv_path = tmp_path / "contacts.csv"
    shutil.copy(SAMPLE, csv_path)
    base = dict(dry_run=False, csv_path=csv_path, from_email="me@modagir.app", from_name="Me",
                min_gap_seconds=0, max_gap_seconds=0)
    base.update(kw)
    return Settings(**base)


def rows(s: Settings) -> list[dict]:
    with open(s.csv_path, encoding="utf-8") as f:
        return list(csv.DictReader(f))


# ------------------------------------------------------------------ scheduler
def test_tz_aliases_and_country():
    assert scheduler.resolve_tz("EST").key == "America/New_York"
    assert scheduler.resolve_tz("aedt").key == "Australia/Sydney"
    assert scheduler.resolve_tz("", "ES").key == "Europe/Madrid"
    assert scheduler.resolve_tz("", "US") is None  # multi-timezone country needs explicit tz
    assert scheduler.resolve_tz("Not/AZone") is None


def test_window_and_weekend():
    s = Settings()
    ny = scheduler.resolve_tz("America/New_York")
    key = "a@b.com"
    tgt = scheduler.target_time(s, date(2026, 12, 14), ny, key)
    assert tgt.hour == 9 and tgt.minute < 63 * 1  # within first 70% of 90 min
    after = tgt.astimezone(timezone.utc)
    assert scheduler.is_due(s, after, ny, key)[0]
    assert not scheduler.is_due(s, datetime(2026, 12, 14, 16, 0, tzinfo=timezone.utc), ny, key)[0]  # 11:00 NY
    assert not scheduler.is_due(s, datetime(2026, 12, 13, 14, 55, tzinfo=timezone.utc), ny, key)[0]  # Sunday


def test_sydney_monday_is_sunday_utc():
    s = Settings()
    syd = scheduler.resolve_tz("AEDT")
    # Mon 14 Dec 10:20 Sydney == Sun 13 Dec 23:20 UTC
    assert scheduler.is_due(s, datetime(2026, 12, 13, 23, 20, tzinfo=timezone.utc), syd, "x@y.com")[0]


def test_business_days_and_warmup():
    assert scheduler.add_business_days(date(2026, 12, 11), 1) == date(2026, 12, 14)  # Fri -> Mon
    s = Settings(warmup_start=date(2026, 12, 1), warmup_ramp=[5, 10], max_per_day=15)
    assert scheduler.warmup_cap(s, date(2026, 12, 3)) == 5
    assert scheduler.warmup_cap(s, date(2026, 12, 30)) == 10


# ------------------------------------------------------------------ templates
def test_template_refuses_empty_personal_line():
    with pytest.raises(templates.TemplateError):
        templates.render("focus_question", {"first_name": "A", "personal_line": "", "from_name": "Me"})


def test_template_link_limit(tmp_path):
    ctx = {"first_name": "A", "personal_line": "see https://x.com and www.y.com", "from_name": "Me"}
    with pytest.raises(templates.TemplateError):
        templates.render("focus_question", ctx)


# ------------------------------------------------------------------ live run with fake SMTP/IMAP
class FakeSMTP:
    outbox: list = []

    def __init__(self, s):
        pass

    def __enter__(self):
        return self

    def send(self, msg):
        FakeSMTP.outbox.append(msg)

    def __exit__(self, *a):
        pass


class FakeIMAP:
    replied: set = set()

    def __init__(self, s):
        pass

    def __enter__(self):
        return self

    def has_reply(self, email, since):
        return email in FakeIMAP.replied

    def has_bounce(self, email, since):
        return False

    def __exit__(self, *a):
        pass


@pytest.fixture
def live(monkeypatch):
    FakeSMTP.outbox = []
    FakeIMAP.replied = set()
    monkeypatch.setattr(cli, "SmtpSender", FakeSMTP)
    import outreach.replies
    monkeypatch.setattr(outreach.replies, "ReplyChecker", FakeIMAP)
    monkeypatch.setattr(cli.time, "sleep", lambda s: None)

    def at(when: str):
        monkeypatch.setattr(cli, "parse_now", lambda v: datetime.fromisoformat(when))
    return at


def run_args(**kw):
    return argparse.Namespace(dry_run=False, live=True, now=None, **kw)


def test_live_run_sends_and_marks(tmp_path, live):
    s = settings(tmp_path)
    live("2026-12-14T17:59:00+00:00")  # 09:59 Los Angeles
    assert cli.cmd_run(s, run_args()) == 0
    sent_to = sorted(m["To"] for m in FakeSMTP.outbox)
    assert sent_to == ["maya@lumenstudio.example", "priya@quietco.example"]
    by = {r["email"]: r for r in rows(s)}
    assert by["maya@lumenstudio.example"]["status"] == "sent"
    assert by["maya@lumenstudio.example"]["message_id"].startswith("<")
    assert by["priya@quietco.example"]["status"] == "followed_up"
    fu = next(m for m in FakeSMTP.outbox if m["To"] == "priya@quietco.example")
    assert fu["In-Reply-To"] == "<sample.1@modagir.app>" and fu["Subject"].startswith("Re: ")
    assert fu.get_content_type() == "text/plain" and not fu.is_multipart()

    # Second run in the same window: nothing is sent twice
    FakeSMTP.outbox.clear()
    cli.cmd_run(s, run_args())
    assert FakeSMTP.outbox == []


def test_reply_stops_followup(tmp_path, live):
    s = settings(tmp_path)
    FakeIMAP.replied = {"priya@quietco.example"}
    live("2026-12-14T17:59:00+00:00")
    cli.cmd_run(s, run_args())
    assert [m["To"] for m in FakeSMTP.outbox] == ["maya@lumenstudio.example"]
    assert {r["email"]: r for r in rows(s)}["priya@quietco.example"]["status"] == "replied"


def test_daily_cap(tmp_path, live):
    s = settings(tmp_path, max_per_day=1)  # Priya's sample sent_at is another day, so 1 slot left
    live("2026-12-14T17:59:00+00:00")
    cli.cmd_run(s, run_args())
    assert len(FakeSMTP.outbox) == 1


def test_dry_run_env_blocks_live(tmp_path, live):
    s = settings(tmp_path, dry_run=True)
    live("2026-12-14T17:59:00+00:00")
    cli.cmd_run(s, run_args())
    assert FakeSMTP.outbox == []
    assert rows(s) == list(csv.DictReader(open(SAMPLE, encoding="utf-8")))


def test_test_recipient_redirects(tmp_path, live):
    s = settings(tmp_path, test_recipient="me+test@modagir.app")
    live("2026-12-14T14:50:00+00:00")  # 09:50 New York
    cli.cmd_run(s, run_args())
    assert [m["To"] for m in FakeSMTP.outbox] == ["me+test@modagir.app"]


# ------------------------------------------------------------------ Turkish templates
def test_turkish_first_and_followup(tmp_path, live):
    s = settings(tmp_path)
    data = list(csv.reader(open(s.csv_path, encoding="utf-8")))
    h = data[0]
    data[6][h.index("template")] = "focus_question_tr"  # Priya's row: already sent, follow-up due
    with open(s.csv_path, "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows(data)
    live("2026-12-14T17:59:00+00:00")
    cli.cmd_run(s, run_args())
    fu = next(m for m in FakeSMTP.outbox if m["To"] == "priya@quietco.example")
    body = fu.get_content()
    assert "Gözden kaçmış" in body and "Kurucu, Moda Gir" in body
    r = templates.render("focus_question_tr", {"greeting": "Merhaba Cem", "personal_line": "x", "from_name": "P"})
    assert "Moda Gir (modagir.app)" in r.body and "Kurucu, Moda Gir" in r.body


# ------------------------------------------------------------------ greetings
@pytest.mark.parametrize("row,expected", [
    ({"first_name": "Cem", "last_name": "Say", "title": "Prof. Dr.", "template": "focus_question_tr"}, "Sayın Prof. Dr. Cem Say,"),
    ({"first_name": "Cem", "last_name": "Say", "template": "focus_question_tr"}, "Merhaba Cem,"),
    ({"first_name": "BJ", "last_name": "Fogg", "title": "Prof.", "template": "focus_question"}, "Dear Prof. Fogg,"),
    ({"first_name": "Ali", "last_name": "Abdaal", "template": "success_stories"}, "Hi Ali,"),
    ({"first_name": "Murat", "greeting": "Sayın Hocam", "template": "focus_question_tr"}, "Sayın Hocam,"),
])
def test_greeting(row, expected):
    from outreach import store as st
    s = Settings(from_name="P")
    r = cli.render_for(s, st.Row(0, {**row, "personal_line": "x"}), "first")
    assert r.body.splitlines()[0] == expected


# ------------------------------------------------------------------ public-log redaction
def test_redaction_hides_contacts(tmp_path, live, monkeypatch, capsys):
    from outreach import redact, store as st
    monkeypatch.setattr(redact, "ENABLED", True)
    import sys
    monkeypatch.setattr(sys, "stdout", redact.RedactingStream(sys.stdout))
    s = settings(tmp_path, dry_run=True)
    live("2026-12-14T17:59:00+00:00")
    cli.setup_logging(False)
    cli.cmd_run(s, argparse.Namespace(dry_run=True, live=False, now=None))
    cli.cmd_preview(s, argparse.Namespace(now="2026-12-14T06:00Z", all=True))
    out = capsys.readouterr().out
    for leak in ("maya@lumenstudio.example", "priya@quietco.example", "Maya", "Priya", "batch-film", "Gözden"):
        assert leak not in out, leak
    assert "m***@l***.example" in out and "row 3" in out
    assert redact.redact("a.b@x.co.uk") == "a***@x***.uk"
