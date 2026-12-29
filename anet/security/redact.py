"""Secret and personal-data masking.

Everything the agent retrieves passes through `Redactor.redact` *before* it is stored as
evidence, written to a trace, shown in a package, or sent to an LLM. Masking therefore
happens at the boundary of the approved environment, not as an afterthought.

Design notes
* Service-account identities (``*.iam.gserviceaccount.com``) are infrastructure identities,
  not personal data, and are essential for permission diagnosis — they are kept.
* Each masked value is replaced by a typed placeholder plus a short stable fingerprint, so an
  engineer can still tell that two log lines carried the *same* secret without seeing it.
"""
from __future__ import annotations

import hashlib
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Callable


def _fp(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8", "ignore")).hexdigest()[:6]


def _luhn_ok(digits: str) -> bool:
    total, alt = 0, False
    for ch in reversed(digits):
        d = ord(ch) - 48
        if alt:
            d *= 2
            if d > 9:
                d -= 9
        total += d
        alt = not alt
    return total % 10 == 0


@dataclass
class _Rule:
    kind: str
    pattern: re.Pattern
    group: int = 0  # which group holds the sensitive value (0 = whole match)
    check: Callable[[str], bool] | None = None


SERVICE_ACCOUNT_RE = re.compile(r"@[\w.-]+\.iam\.gserviceaccount\.com$", re.I)

_RULES: list[_Rule] = [
    _Rule("private_key", re.compile(
        r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)", re.S)),
    _Rule("private_key", re.compile(r'"private_key"\s*:\s*"([^"]+)"'), 1),
    _Rule("gcp_oauth_token", re.compile(r"\bya29\.[0-9A-Za-z_\-.]{10,}")),
    _Rule("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_\-]{30,}")),
    _Rule("aws_access_key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    _Rule("github_token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b")),
    _Rule("slack_token", re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}")),
    _Rule("jwt", re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}")),
    _Rule("bearer_token", re.compile(r"(?i)\bbearer\s+([A-Za-z0-9._~+/\-]{12,}=*)"), 1),
    _Rule("url_credentials", re.compile(r"\b[a-z][a-z0-9+.\-]*://[^\s:/@]+:([^\s@/]+)@"), 1),
    _Rule("secret_assignment", re.compile(
        r"(?i)\b(?:password|passwd|pwd|secret|client_secret|api[_\-]?key|apikey|access[_\-]?key|"
        r"secret[_\-]?key|auth[_\-]?token|access[_\-]?token|refresh[_\-]?token|token)\b"
        r"[\"']?\s*[:=]\s*[\"']?([^\s\"',;&}]{4,})"), 1,
          lambda v: (any(c.isdigit() for c in v) or len(v) >= 16 or not v.isalpha())
          and v.lower() not in {"none", "null", "true", "false", "redacted", "masked", "unset", "required"}),
    _Rule("email", re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")),
    _Rule("phone", re.compile(r"(?<![\w.+])\+\d{1,3}[\s\-]?\(?\d{2,5}\)?[\s\-]?\d{3,4}[\s\-]?\d{3,5}(?![\w.])")),
    _Rule("phone", re.compile(r"(?<![\w.])\(\d{3}\)\s?\d{3}-\d{4}(?![\w.])")),
    _Rule("phone", re.compile(r"(?<![\w.\-])\d{3}-\d{3}-\d{4}(?![\w.\-])")),
    _Rule("national_id", re.compile(r"(?<![\w.])\d{4}\s\d{4}\s\d{4}(?![\w.])")),  # Aadhaar-like
    _Rule("national_id", re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")),  # PAN-like
    _Rule("national_id", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),  # SSN-like
    _Rule("payment_card", re.compile(r"(?<![\w.])(?:\d[ \-]?){13,19}(?![\w.])"), 0,
          lambda v: _luhn_ok(re.sub(r"\D", "", v)) and 13 <= len(re.sub(r"\D", "", v)) <= 19
          and len(set(re.sub(r"\D", "", v))) > 2),
]


@dataclass
class Redactor:
    enabled: bool = True
    counts: Counter = field(default_factory=Counter)

    def redact(self, text: str) -> str:
        if not self.enabled or not text:
            return text
        for rule in _RULES:
            text = rule.pattern.sub(lambda m, r=rule: self._mask(m, r), text)
        return text

    def _mask(self, m: re.Match, rule: _Rule) -> str:
        whole = m.group(0)
        value = m.group(rule.group) if rule.group else whole
        if value is None or value.startswith("[REDACTED"):
            return whole
        if rule.check is not None and not rule.check(value):
            return whole
        if rule.kind == "email":
            if SERVICE_ACCOUNT_RE.search(value):
                return whole  # infrastructure identity, not personal data
            domain = value.split("@", 1)[1]
            placeholder = f"[REDACTED:email#{_fp(value)}@{domain}]"
        else:
            placeholder = f"[REDACTED:{rule.kind}#{_fp(value)}]"
        self.counts[rule.kind] += 1
        if rule.group:
            start, end = m.span(rule.group)
            s0 = m.start(0)
            return whole[: start - s0] + placeholder + whole[end - s0:]
        return placeholder

    def redact_obj(self, obj: Any) -> Any:
        if isinstance(obj, str):
            return self.redact(obj)
        if isinstance(obj, list):
            return [self.redact_obj(x) for x in obj]
        if isinstance(obj, tuple):
            return tuple(self.redact_obj(x) for x in obj)
        if isinstance(obj, dict):
            return {k: self.redact_obj(v) for k, v in obj.items()}
        return obj

    def summary(self) -> dict[str, int]:
        return dict(sorted(self.counts.items()))
