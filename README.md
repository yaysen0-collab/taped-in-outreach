# Taped In · Success Stories outreach

> **Only need email verification?** See [`apps-script/`](apps-script/KURULUM.md): a menu inside Google Sheets that verifies selected addresses with Hunter.io. No server, no sending.

Small, personal, plain-text outreach (10–20 emails a day) sent from your real Google Workspace
mailbox. Each email lands at 09:00–10:30 in the recipient's local time. Your Google Sheet holds
the state of every contact.

```
Google Sheet (contacts + status)
   │  verify      Hunter Email Finder / Verifier  (fallback: syntax + MX, counted as "risky")
   │  preview     render each email + its local send slot, refuse empty personalization
   │  run         every 20 min (GitHub Actions): due in local window? caps OK? → SMTP send
   │  sync-replies IMAP: reply → "replied" (no follow-up), bounce → "bounced"
   ▼
Gmail "Sent" folder + sheet status + logs/events.jsonl
```

## Contact lifecycle (`status` column)

`new` → `verify` → `verified` | `risky` | `invalid` | `needs_email`
→ (you set `approved=yes`) → `run` → `sent` → (4 business days, no reply) → `followed_up`
→ `replied` / `bounced` / `do_not_contact` (set by hand) are final.

A row is sent only when **all** of these are true:
- `verify_status=valid`, or it is risky (`accept_all`, `webmail`, `unknown`, `local_ok`) and `allow_risky=yes`
- `approved=yes` and `personal_line` is filled in (empty fields block the send)
- its timezone is known (`timezone`: IANA name or EST/PST/CET/AEDT…, or a single-timezone `country`)
- it is a weekday, between 09:00 and 10:30 in the recipient's time, and the daily, per-run and per-domain limits still have room

## Sheet columns

You can set these yourself: `first_name, last_name, title, greeting, company, domain, role, email, timezone, country, template, personal_line, approved, allow_risky, notes`

The script writes these: `status, verify_status, verify_score, email_source, sent_at, subject, message_id, followup_sent_at, replied_at, last_error, updated_at`

Headers are matched loosely (`First Name` = `first_name`). Missing columns are added **at the end**.
Your existing columns are never moved.

`template` = a file name in `templates/`: `focus_question`, `success_stories` (English, brand "Taped In") or `focus_question_tr`, `success_stories_tr` (Turkish, brand "Moda Gir"). Empty = `DEFAULT_TEMPLATE`. A `_tr` first email gets the `_tr` follow-up and signature automatically.

Use a dedicated tab (default `Outreach`, created automatically) with headers in row 1. Do not point `SHEET_TAB` at a designed dashboard tab (merged title rows, counters, formulas).

`title` (e.g. `Prof. Dr.`) makes the greeting formal: "Sayın Prof. Dr. Cem Say," (tr) / "Dear Prof. Fogg," (en). Empty: "Merhaba Cem," / "Hi Cem,". `greeting` overrides it completely (e.g. `Sayın Hocam`).

## Commands

```bash
python -m outreach doctor [--connect]          # config, SPF/DKIM/DMARC, Hunter quota, store (+SMTP/IMAP login)
python -m outreach verify [--live] [--limit N] # without --live: shows what it would do, no credits spent
python -m outreach preview [--all] [--now ISO] # renders every email + local slot
python -m outreach run --dry-run [--now ISO]   # simulate a run at any moment
python -m outreach test-send [--live] [--to me@…]  # ONE email to yourself
python -m outreach run --live                  # real send (only if DRY_RUN=false)
python -m pytest -q                            # tests (fake SMTP/IMAP)
```
