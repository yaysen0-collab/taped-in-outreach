"""Plain-text templates.

File format (templates/<name>.txt):
    Subject: one question about your focus ritual
    <blank line>
    Hi {{first_name}},
    ...
    {{signature}}

Placeholders use {{double_braces}}; any column of the sheet can be used.
Rendering FAILS (instead of sending something generic) when a placeholder is empty.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .config import ROOT

TEMPLATE_DIR = ROOT / "templates"
PLACEHOLDER = re.compile(r"\{\{\s*([a-zA-Z0-9_]+)\s*\}\}")
URL_RE = re.compile(r"(?<![@\w.])(?:https?://|www\.)?[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:com|app|io|co|net|org|me|ai|ly|so)\b(?:/\S*)?", re.I)
# Words that commonly trip filters or read as mass marketing. Warn only.
SPAMMY = ["free", "guarantee", "act now", "limited time", "click here", "100%", "$$$", "winner", "risk-free", "!!!"]
MAX_WORDS = 140
MAX_LINKS_FIRST_EMAIL = 1


class TemplateError(ValueError):
    pass


@dataclass
class Rendered:
    subject: str
    body: str
    warnings: list[str]


def load(name: str) -> tuple[str, str]:
    path = TEMPLATE_DIR / f"{name}.txt"
    if not path.exists():
        raise TemplateError(f"template '{name}' not found ({path.name})")
    text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    first, _, rest = text.partition("\n")
    if not first.lower().startswith("subject:"):
        raise TemplateError(f"{path.name}: first line must be 'Subject: ...'")
    return first.split(":", 1)[1].strip(), rest.lstrip("\n")


def _fill(text: str, ctx: dict, where: str) -> str:
    missing: list[str] = []

    def sub(m: re.Match) -> str:
        val = str(ctx.get(m.group(1), "") or "").strip()
        if not val:
            missing.append(m.group(1))
        return val

    out = PLACEHOLDER.sub(sub, text)
    if missing:
        raise TemplateError(f"{where}: empty field(s) {sorted(set(missing))}")
    return out


def lang_of(name: str) -> str:
    """'focus_question_tr' -> 'tr'; no 2-letter suffix -> ''."""
    head, _, tail = name.rpartition("_")
    return tail if head and len(tail) == 2 and tail.isalpha() else ""


def exists(name: str) -> bool:
    return (TEMPLATE_DIR / f"{name}.txt").exists()


def signature(ctx: dict, lang: str = "") -> str:
    path = TEMPLATE_DIR / (f"signature_{lang}.txt" if lang and exists(f"signature_{lang}") else "signature.txt")
    return _fill(path.read_text(encoding="utf-8").strip(), ctx, "signature") if path.exists() else ctx.get("from_name", "")


def render(name: str, ctx: dict, first_touch: bool = True) -> Rendered:
    subj_t, body_t = load(name)
    ctx = {**ctx}
    ctx["signature"] = signature(ctx, lang_of(name))
    subject = _fill(subj_t, ctx, f"{name} subject")
    body = _fill(body_t, ctx, f"{name} body").strip() + "\n"
    body = re.sub(r"\n{3,}", "\n\n", body)

    warnings: list[str] = []
    words = len(body.split())
    if words > MAX_WORDS:
        warnings.append(f"{words} words (keep under {MAX_WORDS} for cold email)")
    links = URL_RE.findall(body)
    if first_touch and len(links) > MAX_LINKS_FIRST_EMAIL:
        raise TemplateError(f"{len(links)} links in a first email ({links}); max {MAX_LINKS_FIRST_EMAIL}")
    low = f"{subject}\n{body}".lower()
    hits = [w for w in SPAMMY if re.search(rf"(?<!\w){re.escape(w)}(?!\w)", low)]
    if hits:
        warnings.append(f"spam-trigger words: {hits}")
    if len(subject) > 60:
        warnings.append("subject longer than 60 chars")
    if subject.isupper() or "!" in subject:
        warnings.append("subject has caps/exclamation")
    return Rendered(subject=subject, body=body, warnings=warnings)
