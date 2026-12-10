"""DNS helpers: sender-domain authentication (SPF/DKIM/DMARC) and recipient MX checks."""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

import dns.exception
import dns.resolver

_resolver = dns.resolver.Resolver()
_resolver.lifetime = 6.0


@dataclass
class Check:
    name: str
    level: str  # PASS | WARN | FAIL | SKIP
    detail: str


@lru_cache(maxsize=1)
def dns_available() -> bool:
    """Canary: if even gmail.com has no MX, the resolver itself is broken (sandbox, offline)."""
    try:
        _resolver.resolve("gmail.com", "MX")
        return True
    except Exception:
        return False


def txt_records(name: str) -> list[str]:
    try:
        ans = _resolver.resolve(name, "TXT")
    except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer):
        return []
    return [b"".join(r.strings).decode(errors="replace") for r in ans]


@lru_cache(maxsize=2048)
def mx_hosts(domain: str) -> tuple[str, ...] | None:
    """MX hosts, () if the domain has none, None if DNS could not answer."""
    try:
        ans = _resolver.resolve(domain, "MX")
        return tuple(sorted(str(r.exchange).rstrip(".") for r in ans))
    except dns.resolver.NXDOMAIN:
        return ()
    except dns.resolver.NoAnswer:
        # RFC 5321 implicit MX: a domain with an A record can still receive mail
        try:
            _resolver.resolve(domain, "A")
            return (domain,)
        except Exception:
            return ()
    except dns.exception.DNSException:
        return None


def check_sender_domain(domain: str, dkim_selector: str, spf_include: str) -> list[Check]:
    if not domain:
        return [Check("domain", "FAIL", "FROM_EMAIL is not set")]
    if not dns_available():
        return [Check("dns", "SKIP", "DNS not reachable from this machine; run `doctor` locally or in CI")]

    out: list[Check] = []

    mx = mx_hosts(domain)
    out.append(Check("MX", "PASS" if mx else "FAIL", ", ".join(mx or ()) or "no MX: replies cannot arrive"))

    spf = [t for t in txt_records(domain) if t.lower().startswith("v=spf1")]
    if not spf:
        out.append(Check("SPF", "FAIL", f"no SPF record on {domain}"))
    elif len(spf) > 1:
        out.append(Check("SPF", "FAIL", f"{len(spf)} SPF records (must be exactly one): {spf}"))
    else:
        rec = spf[0]
        if spf_include and f"include:{spf_include}" not in rec:
            out.append(Check("SPF", "FAIL", f"missing include:{spf_include} -> {rec}"))
        elif rec.rstrip().endswith("+all") or rec.rstrip().endswith("?all"):
            out.append(Check("SPF", "WARN", f"weak qualifier, use ~all or -all -> {rec}"))
        else:
            out.append(Check("SPF", "PASS", rec))

    dkim = [t for t in txt_records(f"{dkim_selector}._domainkey.{domain}") if "p=" in t]
    out.append(Check(
        "DKIM", "PASS" if dkim else "FAIL",
        f"{dkim_selector}._domainkey found" if dkim
        else f"no DKIM key at {dkim_selector}._domainkey.{domain} (Workspace Admin > Gmail > Authenticate email)",
    ))

    dmarc = [t for t in txt_records(f"_dmarc.{domain}") if t.lower().startswith("v=dmarc1")]
    if not dmarc:
        out.append(Check("DMARC", "FAIL", f"no record at _dmarc.{domain}"))
    else:
        rec = dmarc[0].replace(" ", "").lower()
        policy = next((p.split("=")[1] for p in rec.split(";") if p.startswith("p=")), "")
        level = "PASS" if policy in {"quarantine", "reject"} else "WARN"
        hint = "" if level == "PASS" else " (p=none is OK to start; move to quarantine after 2-4 clean weeks)"
        out.append(Check("DMARC", level, dmarc[0] + hint))
    return out
