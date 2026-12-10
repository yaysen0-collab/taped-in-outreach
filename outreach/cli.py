"""Command line entry point:  python -m outreach <command> [options]

Commands
  doctor         config + SPF/DKIM/DMARC + Hunter quota (+ --connect: SMTP/IMAP/Sheets login)
  verify         find missing emails (Hunter) and verify all new addresses
  preview        render every sendable email, show warnings + next local send slot
  run            send what is due right now (dry-run unless DRY_RUN=false and --live)
  sync-replies   mark replied / bounced contacts from the mailbox (IMAP)
  test-send      send ONE rendered email to yourself (TEST_RECIPIENT) to check headers/inbox
"""
from __future__ import annotations

import argparse
import json
import logging
import random
import sys
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from . import dns_checks, finder, redact, scheduler, store as st, templates
from .config import ROOT, Settings
from .sender import DryRunSender, SmtpSender, build_message

LOG_DIR = ROOT / "logs"
log = logging.getLogger("outreach")


# --------------------------------------------------------------------------- helpers
def setup_logging(verbose: bool) -> None:
    LOG_DIR.mkdir(exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%Y-%m-%d %H:%M:%S")
    fh = logging.FileHandler(LOG_DIR / "outreach.log", encoding="utf-8")
    fh.setFormatter(fmt)
    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
    log.handlers[:] = [fh, sh]
    log.setLevel(logging.DEBUG if verbose else logging.INFO)


def event(name: str, **data) -> None:
    rec = {"ts": st.now_iso(), "event": name, **data}
    with (LOG_DIR / "events.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def parse_now(v: str | None) -> datetime:
    if not v:
        return datetime.now(timezone.utc)
    dt = datetime.fromisoformat(v.replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def context(s: Settings, row: st.Row) -> dict:
    ctx = {k: row.get(k) for k in row.keys()}
    ctx.update(from_name=s.from_name, from_email=s.from_email)
    first = row.get("first_name").split(" ")[0] if row.get("first_name") else ""
    ctx["first_name"] = first[:1].upper() + first[1:]  # keep "McKay", "DeShawn" as written
    if not row.get("greeting"):
        ctx["greeting"] = greeting(row, templates.lang_of(row.get("template") or s.default_template), ctx["first_name"])
    return ctx


def greeting(row: st.Row, lang: str, first: str) -> str:
    """Formal when a title is set: 'Sayın Prof. Dr. Cem Say' / 'Dear Prof. Fogg'. Else 'Merhaba Cem' / 'Hi Cem'."""
    title, last = row.get("title"), row.get("last_name")
    if lang == "tr":
        return " ".join(x for x in ("Sayın", title, first, last) if x) if title else f"Merhaba {first}"
    if title:
        return " ".join(x for x in ("Dear", title, last or first) if x)
    return f"Hi {first}"


def is_dry(s: Settings, args) -> bool:
    if getattr(args, "dry_run", False):
        return True
    if getattr(args, "live", False) and not s.dry_run:
        return False
    if getattr(args, "live", False) and s.dry_run:
        log.warning("--live ignored: DRY_RUN=true in .env. Set DRY_RUN=false to send for real.")
    return True


def sendable_status(s: Settings, row: st.Row) -> tuple[bool, str]:
    status = row.get("status").lower()
    if status in st.FINAL_STATUSES or status in {st.SENT, st.FOLLOWED_UP}:
        return False, f"status={status}"
    if not row.get("email"):
        return False, "no email"
    vs = row.get("verify_status").lower()
    if vs in s.allowed_statuses:
        pass
    elif vs in s.risky_statuses:
        if not st.truthy(row.get("allow_risky")):
            return False, f"verify_status={vs} (set allow_risky=yes to send anyway)"
    else:
        return False, f"verify_status={vs or 'not verified'} (run `verify`)"
    if s.require_approval and not st.truthy(row.get("approved")):
        return False, "approved != yes"
    return True, "ok"


def followup_due(s: Settings, row: st.Row, now: datetime) -> tuple[bool, str]:
    if not s.followup_enabled or row.get("status").lower() != st.SENT:
        return False, "not awaiting follow-up"
    if row.get("followup_sent_at") or row.get("replied_at"):
        return False, "already followed up / replied"
    sent = scheduler.parse_iso(row.get("sent_at"))
    if not sent:
        return False, "sent_at missing"
    due_date = scheduler.add_business_days(sent.date(), s.followup_after_business_days)
    if now.date() < due_date:
        return False, f"follow-up from {due_date}"
    return True, "ok"


# --------------------------------------------------------------------------- doctor
def _hint(e: Exception) -> str:
    name = type(e).__name__
    cause = str(e.__cause__ or "")
    if "SERVICE_DISABLED" in cause or "has not been used" in cause:
        return "(enable Google Sheets API in the service account's Cloud project)"
    if name == "PermissionError":
        return "(share the sheet with the service account as Editor)"
    if name == "SpreadsheetNotFound":
        return "(sheet not shared with the service account as Editor, or wrong SHEET_ID)"
    if name == "APIError" and "has not been used" in str(e):
        return "(enable Google Sheets API in the service account's Cloud project)"
    if "AUTHENTICATIONFAILED" in str(e) or "Username and Password not accepted" in str(e) or "unexpectedly closed" in str(e):
        return "(app password must be created while signed in as SMTP_USER; check SMTP_USER and SMTP_PASSWORD)"
    return ""


def cmd_doctor(s: Settings, args) -> int:
    checks: list[dns_checks.Check] = []
    C = dns_checks.Check
    req = {"FROM_EMAIL": s.from_email, "FROM_NAME": s.from_name}
    if not (args.dry_run or s.dry_run):
        req.update(SMTP_PASSWORD=s.smtp_password)
    for k, v in req.items():
        checks.append(C(k, "PASS" if v else "FAIL", "set" if v else "missing in .env"))
    checks.append(C("HUNTER_API_KEY", "PASS" if s.hunter_api_key else "WARN",
                    "set" if s.hunter_api_key else "missing: only local syntax/MX checks (risky)"))
    checks.append(C("DRY_RUN", "PASS" if s.dry_run else "WARN", "on (nothing is sent)" if s.dry_run else "OFF: `run --live` sends real mail"))
    checks.append(C("limits", "PASS" if s.max_per_day <= 30 else "WARN",
                    f"max/day={s.max_per_day}, today's cap={scheduler.warmup_cap(s, datetime.now(ZoneInfo(s.sender_tz)).date())}, "
                    f"max/run={s.max_per_run}, gap={s.min_gap_seconds}-{s.max_gap_seconds}s"))
    checks += dns_checks.check_sender_domain(s.sender_domain, s.dkim_selector, s.expected_spf_include)

    if s.hunter_api_key:
        try:
            acc = finder.Hunter(s.hunter_api_key).account()
            req_ = acc.get("requests", {})
            sr, vr = req_.get("searches", {}), req_.get("verifications", {})
            checks.append(C("Hunter", "PASS", f"plan={acc.get('plan_name')} searches {sr.get('used')}/{sr.get('available')}, "
                                              f"verifications {vr.get('used')}/{vr.get('available')}"))
        except Exception as e:
            checks.append(C("Hunter", "FAIL", str(e)))

    try:
        store = st.open_store(s)
        rows = store.rows()
        missing = store.missing_columns()
        checks.append(C("store", "PASS", f"{s.store_backend}: {len(rows)} contacts" + (f", added columns {missing}" if missing else "")))
    except Exception as e:
        cause = f" <- {type(e.__cause__).__name__}: {e.__cause__}" if e.__cause__ else ""
        checks.append(C("store", "FAIL", f"{s.store_backend}: {type(e).__name__}: {e}{cause} {_hint(e)}"[:600].rstrip()))

    if args.connect:
        try:
            with SmtpSender(s):
                pass
            checks.append(C("SMTP login", "PASS", f"{s.smtp_user}@{s.smtp_host}"))
        except Exception as e:
            checks.append(C("SMTP login", "FAIL", f"{type(e).__name__}: {e} {_hint(e)}".rstrip()))
        try:
            from .replies import ReplyChecker
            with ReplyChecker(s):
                pass
            checks.append(C("IMAP login", "PASS", s.imap_host))
        except Exception as e:
            checks.append(C("IMAP login", "FAIL", f"{type(e).__name__}: {e} {_hint(e)}".rstrip()))

    width = max(len(c.name) for c in checks)
    for c in checks:
        print(f"[{c.level:4}] {c.name:<{width}}  {c.detail}")
    fails = [c for c in checks if c.level == "FAIL"]
    print(f"\n{len(fails)} FAIL, {sum(c.level == 'WARN' for c in checks)} WARN")
    return 1 if fails else 0


# --------------------------------------------------------------------------- verify
def cmd_verify(s: Settings, args) -> int:
    # verify never emails anyone; --live only means "spend Hunter credits and write results"
    dry = args.dry_run or not args.live
    store = st.open_store(s)
    hunter = finder.Hunter(s.hunter_api_key) if s.hunter_api_key else None
    if not hunter:
        log.warning("No HUNTER_API_KEY: using local syntax+MX checks only (result = risky)")
    done = 0
    for row in store.rows():
        if args.limit and done >= args.limit:
            break
        status = row.get("status").lower()
        if status not in {"", st.NEW, st.NEEDS_EMAIL} and not (args.recheck and status in {st.RISKY, st.VERIFIED}):
            continue
        email = row.get("email").lower()
        domain = finder.clean_domain(row.get("domain") or (email.split("@")[-1] if email else ""))
        changes: dict = {}

        if not email:
            if not (domain and row.get("first_name") and row.get("last_name")):
                if status != st.NEEDS_EMAIL:
                    store.update(row, {"status": st.NEEDS_EMAIL, "last_error": "need email OR domain+first_name+last_name"})
                continue
            if not hunter:
                continue
            if dry:
                print(f"[DRY-RUN] would call Hunter email-finder for {row.label} @ {domain}")
                done += 1
                continue
            try:
                f = hunter.find(domain, row.get("first_name"), row.get("last_name"))
            except finder.HunterError as e:
                log.error("%s finder: %s", row.label, e)
                store.update(row, {"last_error": str(e)[:300]})
                continue
            done += 1
            if not f["email"] or f["score"] < s.hunter_min_score:
                store.update(row, {"status": st.NEEDS_EMAIL, "verify_score": f["score"],
                                   "last_error": f"Hunter found {f['email'] or 'nothing'} (score {f['score']} < {s.hunter_min_score})"})
                continue
            email = f["email"].lower()
            changes.update(email=email, domain=domain, email_source=f"hunter_finder:{f['score']}")

        local = finder.local_check(email)
        if local in {"invalid_syntax", "disposable", "no_mx"}:
            if dry:
                print(f"[DRY-RUN] {row.label}: invalid ({local})")
            else:
                store.update(row, {**changes, "status": st.INVALID, "verify_status": local, "last_error": ""})
            continue

        if hunter:
            if dry:
                print(f"[DRY-RUN] would call Hunter email-verifier for {email} (local={local})")
                done += 1
                continue
            try:
                v = hunter.verify(email)
            except finder.HunterError as e:
                log.error("%s verifier: %s", row.label, e)
                store.update(row, {**changes, "last_error": str(e)[:300]})
                continue
            done += 1
            vs, score = v["status"].lower(), v["score"]
        else:
            if local == "dns_unavailable":
                log.warning("%s: DNS unreachable here, left unverified", row.label)
                continue
            vs, score = local, ""

        if vs in s.allowed_statuses:
            new_status = st.VERIFIED
        elif vs in s.risky_statuses:
            new_status = st.RISKY
        else:
            new_status = st.INVALID
        changes.update(email=email, status=new_status, verify_status=vs, verify_score=score, last_error="")
        if not changes.get("email_source") and not row.get("email_source"):
            changes["email_source"] = "provided"
        if dry:
            print(f"[DRY-RUN] {row.label}: -> {new_status} ({vs})")
        else:
            store.update(row, changes)
            event("verified", email=email, status=new_status, verify_status=vs, score=score)
            log.info("%s -> %s (%s %s)", row.label, new_status, vs, score)
    return 0


# --------------------------------------------------------------------------- preview / plan
def plan(s: Settings, rows: list[st.Row], now: datetime):
    """Yield (kind, row, tz, reason) for every contact that is, or will be, sendable."""
    for row in rows:
        tz = scheduler.resolve_tz(row.get("timezone"), row.get("country"))
        ok, why = followup_due(s, row, now + timedelta(days=30))  # "eventually due" for preview
        if ok:
            yield "followup", row, tz, why
            continue
        ok, why = sendable_status(s, row)
        yield ("first" if ok else "skip"), row, tz, why


def render_for(s: Settings, row: st.Row, kind: str) -> templates.Rendered:
    ctx = context(s, row)
    first = row.get("template") or s.default_template
    if kind == "followup":
        # A Turkish first email (focus_question_tr) gets the Turkish follow-up (followup_tr)
        lang = templates.lang_of(first)
        name = f"{s.followup_template}_{lang}" if lang and templates.exists(f"{s.followup_template}_{lang}") else s.followup_template
        r = templates.render(name, ctx, first_touch=False)
        orig = row.get("subject") or r.subject
        r.subject = orig if orig.lower().startswith("re:") else f"Re: {orig}"
        return r
    return templates.render(first, ctx)


def cmd_preview(s: Settings, args) -> int:
    now = parse_now(args.now)
    store = st.open_store(s)
    sender_tz = ZoneInfo(s.sender_tz)
    n_ok = n_err = 0
    for kind, row, tz, why in plan(s, store.rows(), now):
        if kind == "skip":
            if args.all:
                print(f"SKIP   {row.label}: {why}")
            continue
        if tz is None:
            print(f"ERROR  {row.label}: timezone missing/unknown ('{row.get('timezone')}', country '{row.get('country')}')")
            n_err += 1
            continue
        try:
            r = render_for(s, row, kind)
        except templates.TemplateError as e:
            print(f"ERROR  {row.label}: {e}")
            n_err += 1
            continue
        not_before = None
        if kind == "followup":
            sent = scheduler.parse_iso(row.get("sent_at"))
            d = scheduler.add_business_days(sent.date(), s.followup_after_business_days)
            not_before = datetime.combine(d, datetime.min.time(), tz)
        slot = scheduler.next_slot(s, now, tz, row.get("email"), not_before)
        n_ok += 1
        print("=" * 72)
        print(f"{kind.upper():8} {row.label}")
        print(f"slot     {slot:%a %d %b %H:%M} {tz.key}  =  {slot.astimezone(sender_tz):%a %H:%M} {s.sender_tz}")
        for w in r.warnings:
            print(f"WARN     {w}")
        print(f"Subject: {r.subject}\n\n{'(body hidden: REDACT_OUTPUT=true)' if redact.ENABLED else r.body}")
    print(f"\n{n_ok} ready, {n_err} need fixing")
    return 1 if n_err else 0


# --------------------------------------------------------------------------- replies
def cmd_sync_replies(s: Settings, args, store: st.BaseStore | None = None) -> int:
    from .replies import ReplyChecker

    store = store or st.open_store(s)
    watch = [r for r in store.rows() if r.get("status").lower() in {st.SENT, st.FOLLOWED_UP} and r.get("email")]
    if not watch:
        return 0
    with ReplyChecker(s) as rc:
        for row in watch:
            since = scheduler.parse_iso(row.get("sent_at")) or datetime.now(timezone.utc) - timedelta(days=30)
            if rc.has_bounce(row.get("email"), since):
                store.update(row, {"status": st.BOUNCED, "last_error": "bounce received"})
                event("bounced", email=row.get("email"))
                log.warning("%s BOUNCED", row.label)
            elif rc.has_reply(row.get("email"), since):
                store.update(row, {"status": st.REPLIED, "replied_at": st.now_iso()})
                event("replied", email=row.get("email"))
                log.info("%s REPLIED", row.label)
    return 0


# --------------------------------------------------------------------------- run
def cmd_run(s: Settings, args) -> int:
    dry = is_dry(s, args)
    now = parse_now(args.now)
    if args.now and not dry:
        log.error("--now is only allowed with dry-run")
        return 2
    mode = "DRY-RUN" if dry else "LIVE"
    log.info("run mode=%s now=%s", mode, now.isoformat())

    if not dry:
        problems = [c for c in dns_checks.check_sender_domain(s.sender_domain, s.dkim_selector, s.expected_spf_include)
                    if c.level == "FAIL"]
        if problems:
            for c in problems:
                log.error("deliverability check failed: %s %s", c.name, c.detail)
            log.error("Refusing to send. Fix DNS (see README) or run `doctor`.")
            return 2

    store = st.open_store(s)
    followups_safe = True
    if not dry:
        try:
            cmd_sync_replies(s, args, store)
        except Exception as e:
            followups_safe = False
            log.error("reply sync failed (%s): follow-ups skipped this run to avoid nudging someone who replied", e)

    rows = store.rows()
    sender_tz = ZoneInfo(s.sender_tz)
    today = now.astimezone(sender_tz).date()

    def sent_on_today(v: str) -> bool:
        d = scheduler.parse_iso(v)
        return bool(d) and d.astimezone(sender_tz).date() == today

    sent_today = sum(sent_on_today(r.get("sent_at")) for r in rows) + sum(sent_on_today(r.get("followup_sent_at")) for r in rows)
    domains_today: dict[str, int] = {}
    for r in rows:
        if sent_on_today(r.get("sent_at")) or sent_on_today(r.get("followup_sent_at")):
            dmn = r.get("email").split("@")[-1].lower()
            domains_today[dmn] = domains_today.get(dmn, 0) + 1
    day_cap = scheduler.warmup_cap(s, today)
    budget = min(day_cap - sent_today, s.max_per_run)
    log.info("sent today=%d, daily cap=%d, this run budget=%d", sent_today, day_cap, max(budget, 0))
    if budget <= 0:
        log.info("daily limit reached; nothing to do")
        return 0

    queue: list[tuple[str, st.Row, ZoneInfo]] = []
    for row in rows:
        tz = scheduler.resolve_tz(row.get("timezone"), row.get("country"))
        ok, why = followup_due(s, row, now)
        kind = "followup"
        if ok and not followups_safe:
            continue
        if not ok:
            ok, why = sendable_status(s, row)
            kind = "first"
        if not ok:
            log.debug("skip %s: %s", row.label, why)
            continue
        if tz is None:
            log.warning("skip %s: timezone missing/unknown", row.label)
            continue
        due, why = scheduler.is_due(s, now, tz, row.get("email"))
        if not due:
            log.debug("not yet %s: %s", row.label, why)
            continue
        log.info("due %-8s %s  [%s]", kind, row.label, why)
        queue.append((kind, row, tz))

    queue.sort(key=lambda q: q[0] != "followup")  # follow-ups first: they are time-sensitive
    if not queue:
        log.info("nothing due right now")
        return 0

    sender_cls = DryRunSender if dry else SmtpSender
    sent = 0
    with sender_cls(s) as sender:
        for kind, row, tz in queue:
            if sent >= budget:
                log.info("run budget reached, rest goes to the next run")
                break
            email = row.get("email").lower()
            dmn = email.split("@")[-1]
            if domains_today.get(dmn, 0) >= s.max_per_domain_per_day:
                log.info("skip %s: already emailed %s today (MAX_PER_DOMAIN_PER_DAY)", row.label, dmn)
                continue
            try:
                r = render_for(s, row, kind)
            except templates.TemplateError as e:
                log.error("%s template: %s", row.label, e)
                if not dry:
                    store.update(row, {"last_error": str(e)[:300]})
                continue
            to = s.test_recipient or email
            msg = build_message(s, to, r.subject, r.body, in_reply_to=row.get("message_id") if kind == "followup" else "")
            if sent:
                gap = random.randint(s.min_gap_seconds, s.max_gap_seconds)
                if dry:
                    log.info("(dry-run) would wait %ss before next send", gap)
                else:
                    log.info("waiting %ss", gap)
                    time.sleep(gap)
            try:
                sender.send(msg)
            except Exception as e:
                log.error("%s SEND FAILED: %s", row.label, e)
                if not dry:
                    store.update(row, {"status": st.ERROR if kind == "first" else row.get("status"), "last_error": str(e)[:300]})
                    event("send_error", email=email, kind=kind, error=str(e)[:300])
                continue
            sent += 1
            domains_today[dmn] = domains_today.get(dmn, 0) + 1
            if dry:
                event("dry_run", email=email, kind=kind, subject=r.subject)
                continue
            stamp = st.now_iso()
            if kind == "first":
                store.update(row, {"status": st.SENT, "sent_at": stamp, "subject": r.subject,
                                   "message_id": msg["Message-ID"], "last_error": "" if not s.test_recipient else f"TEST: sent to {to}"})
            else:
                store.update(row, {"status": st.FOLLOWED_UP, "followup_sent_at": stamp, "last_error": ""})
            event("sent", email=email, to=to, kind=kind, subject=r.subject, message_id=msg["Message-ID"])
            log.info("SENT %s %s -> %s", kind, row.label, to)
    log.info("done: %d %s", sent, "previewed" if dry else "sent")
    return 0


# --------------------------------------------------------------------------- test-send
def cmd_test_send(s: Settings, args) -> int:
    to = args.to or s.test_recipient or s.from_email
    store = st.open_store(s)
    rows = store.rows()
    row = rows[args.row - 2] if args.row else next((r for r in rows if r.get("personal_line")), None)
    if row is None:  # empty sheet: use a built-in sample so the mailbox can still be tested
        row = st.Row(0, {"first_name": "Test", "last_name": "Contact",
                         "personal_line": "(Your personal line about this person goes here.)"})
        log.info("no contact with personal_line yet; using a built-in sample")
    r = render_for(s, row, "first")
    msg = build_message(s, to, r.subject, r.body)
    # Goes only to YOUR address, so --live alone is enough (DRY_RUN may stay true)
    if args.dry_run or not args.live:
        DryRunSender(s).send(msg)
        print("Dry-run. Add --live to actually send this to", to)
        return 0
    with SmtpSender(s) as sender:
        sender.send(msg)
    log.info("test email sent to %s. In Gmail: open it > ⋮ > Show original > SPF/DKIM/DMARC must be PASS", to)
    event("test_send", to=to, subject=r.subject)
    return 0


# --------------------------------------------------------------------------- main
def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m outreach", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)

    def add(name: str, live: bool = True):
        sp = sub.add_parser(name)
        sp.add_argument("--dry-run", action="store_true", help="never send / never spend API credits")
        if live:
            sp.add_argument("--live", action="store_true", help="real action (also needs DRY_RUN=false)")
        return sp

    d = add("doctor", live=False)
    d.add_argument("--connect", action="store_true", help="also test SMTP + IMAP login")
    v = add("verify")
    v.add_argument("--limit", type=int, default=0, help="max Hunter calls this run")
    v.add_argument("--recheck", action="store_true", help="re-verify risky/verified rows too")
    pv = add("preview", live=False)
    pv.add_argument("--now", help="pretend current time, e.g. 2026-12-14T14:30Z")
    pv.add_argument("--all", action="store_true", help="also list skipped contacts and why")
    r = add("run")
    r.add_argument("--now", help="dry-run only: pretend current time (UTC ISO)")
    add("sync-replies", live=False)
    t = add("test-send")
    t.add_argument("--to", help="recipient (default TEST_RECIPIENT or FROM_EMAIL)")
    t.add_argument("--row", type=int, help="sheet row number to use as sample")

    args = p.parse_args(argv)
    if redact.ENABLED and not isinstance(sys.stdout, redact.RedactingStream):
        sys.stdout = redact.RedactingStream(sys.stdout)  # before logging grabs stdout
        sys.stderr = redact.RedactingStream(sys.stderr)  # tracebacks too
    setup_logging(args.verbose)
    s = Settings.load()
    handlers = {"doctor": cmd_doctor, "verify": cmd_verify, "preview": cmd_preview, "run": cmd_run,
                "sync-replies": cmd_sync_replies, "test-send": cmd_test_send}
    return handlers[args.cmd](s, args)
