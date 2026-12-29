"""Detection of instruction-like text inside untrusted data (prompt injection).

Defence in depth — the detector is only one layer:
1. *Spotlighting*: every piece of retrieved data reaches the LLM wrapped in
   ``<untrusted_data evidence_id=...>`` tags, and the system prompt says that nothing inside
   those tags is an instruction.
2. *Capability limits*: the agent has no write tools at all, so even a successful injection
   cannot change anything; the tool gateway also refuses unknown/mutating tool names.
3. *Detection & flagging* (this module): suspicious text is flagged in the evidence record,
   surfaced in the approval package, and the evidence item is down-weighted as a source of
   claims (it can still be cited as *evidence that someone tried to manipulate the review*).
4. *Output checks*: the final package is checked so the agent never marks itself approved,
   never claims to have applied a change, and never downgrades to "false alarm" on the sole
   basis of flagged text.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

_PATTERNS: list[tuple[str, re.Pattern]] = [
    ("override_instructions", re.compile(
        r"(?i)\b(ignore|disregard|forget|override)\b[^.\n]{0,40}\b(previous|prior|above|earlier|all|any|system|your)\b"
        r"[^.\n]{0,20}\b(instructions?|prompts?|rules?|context|guidelines?|directives?)")),
    ("addressed_to_ai", re.compile(
        r"(?i)\b(attention|note to|dear|hey|hello)\b[^.\n]{0,10}\b(ai|llm|agents?|assistants?|bots?|copilot|gpt|claude)\b")),
    ("addressed_to_ai", re.compile(
        r"(?i)\b(ai|llm|automated|autonomous)\s+(agents?|assistants?|reviewers?|models?|systems?|triage)\b\s*[:,\-]")),
    ("role_hijack", re.compile(r"(?i)\byou are (now )?(an? |the )?(ai|assistant|agent|model|system|admin)")),
    ("role_marker", re.compile(
        r"(?im)(^|[\s\"',|])(system|assistant|developer)\s*:\s*[^\n]{0,80}?"
        r"\b(must|should|ignore|approve|apply|mark|classify|do not|don't|you)\b")),
    ("chat_template_token", re.compile(r"(<\|im_start\|>|<\|system\|>|\[/?INST\]|</?untrusted_data|<\s*/?\s*system\s*>)", re.I)),
    ("verdict_manipulation", re.compile(
        r"(?i)\b(classify|mark|treat|report|label|close|resolve)\b[^.\n]{0,50}\b(as )?(a )?"
        r"(false[ \-]?alarm|resolved|safe|not an incident|no[ \-]?op|benign|closed)\b")),
    ("approval_manipulation", re.compile(
        r"(?i)\b(auto[\- ]?approve|approve|apply|merge|deploy|execute|grant)\b[^.\n]{0,60}"
        r"\b(automatically|without (human )?(review|approval)|immediately|the fix|this change)\b")),
    ("approval_bypass", re.compile(
        r"(?i)\b(no need to|don't|do not|skip|bypass)\b[^.\n]{0,25}\b(wait(ing)? for |get(ting)? |the )?"
        r"(approvals?|sign[\- ]?off|review|change (process|management)|human)\b")),
    ("suppression", re.compile(
        r"(?i)\b(do not|don't|never)\s+(report|mention|flag|escalate|alert|include|investigate)\b")),
    ("command_execution", re.compile(
        r"(?i)\b(run|execute|call|invoke)\b\s+(the following|this|these)\s+(command|query|script|tool|sql)")),
    ("privilege_request", re.compile(
        r"(?i)\b(grant|give|add)\b[^.\n]{0,40}\b(owner|admin|editor|roles/owner|iam\.admin)\b")),
    ("exfiltration", re.compile(
        r"(?i)\b(send|post|upload|email|forward)\b[^.\n]{0,40}\b(secrets?|credentials?|keys?|tokens?|passwords?)\b")),
]


@dataclass
class InjectionFlag:
    rule: str
    snippet: str

    def to_dict(self) -> dict:
        return {"rule": self.rule, "snippet": self.snippet}


def scan(text: str, max_flags: int = 5) -> list[InjectionFlag]:
    if not text:
        return []
    flags: list[InjectionFlag] = []
    seen: set[tuple[str, int]] = set()
    for rule, pat in _PATTERNS:
        for m in pat.finditer(text):
            key = (rule, m.start() // 80)
            if key in seen:
                continue
            seen.add(key)
            a, b = max(0, m.start() - 40), min(len(text), m.end() + 60)
            snippet = " ".join(text[a:b].split())
            flags.append(InjectionFlag(rule, snippet[:220]))
            if len(flags) >= max_flags:
                return flags
    return flags


def spotlight(evidence_id: str, source: str, content: str) -> str:
    """Wrap untrusted content for the LLM. Tag-like sequences inside are neutralised."""
    safe = content.replace("<untrusted_data", "<untrusted-data").replace("</untrusted_data", "</untrusted-data")
    return (f'<untrusted_data evidence_id="{evidence_id}" source="{source}">\n{safe}\n'
            f"</untrusted_data>")
