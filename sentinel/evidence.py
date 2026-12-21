"""Evidence store: every fact the agent may cite, with provenance.

An evidence item is created only by the tool gateway, from data actually retrieved from the
bundle. Claims in the diagnosis must reference these IDs; `grounding.py` verifies them.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sentinel.timeutil import iso


@dataclass
class Evidence:
    id: str
    tool: str
    args: dict
    source: str                    # e.g. "logs", "changes", "repo/ingest/orders.py"
    title: str
    content: str                   # redacted text rendering (what the LLM and humans see)
    data: Any = None               # redacted structured payload
    components: list[str] = field(default_factory=list)
    ts_start: datetime | None = None
    ts_end: datetime | None = None
    injection_flags: list[dict] = field(default_factory=list)
    redactions: dict[str, int] = field(default_factory=dict)
    empty: bool = False

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.content.encode("utf-8", "ignore")).hexdigest()[:16]

    def to_dict(self, include_content: bool = True, max_chars: int = 6000) -> dict:
        d = {
            "id": self.id,
            "tool": self.tool,
            "args": self.args,
            "source": self.source,
            "title": self.title,
            "components": self.components,
            "time_range": [iso(self.ts_start), iso(self.ts_end)],
            "empty": self.empty,
            "sha256": self.sha256,
            "injection_flags": self.injection_flags,
            "redactions": self.redactions,
        }
        if include_content:
            c = self.content
            d["content"] = c if len(c) <= max_chars else c[:max_chars] + f"\n... [{len(c) - max_chars} more chars]"
        return d


class EvidenceStore:
    def __init__(self) -> None:
        self._items: dict[str, Evidence] = {}
        self._by_key: dict[str, str] = {}

    def next_id(self) -> str:
        return f"E-{len(self._items) + 1:03d}"

    def add(self, ev: Evidence, dedupe_key: str | None = None) -> Evidence:
        if dedupe_key and dedupe_key in self._by_key:
            return self._items[self._by_key[dedupe_key]]
        self._items[ev.id] = ev
        if dedupe_key:
            self._by_key[dedupe_key] = ev.id
        return ev

    def find_key(self, dedupe_key: str) -> Evidence | None:
        eid = self._by_key.get(dedupe_key)
        return self._items.get(eid) if eid else None

    def get(self, eid: str) -> Evidence | None:
        return self._items.get(eid)

    def __contains__(self, eid: str) -> bool:
        return eid in self._items

    def all(self) -> list[Evidence]:
        return list(self._items.values())

    def __len__(self) -> int:
        return len(self._items)
