"""Read-only access to an incident bundle (see docs/BUNDLE_FORMAT.md).

This is the only module that touches bundle files. It opens files in read mode only, refuses
paths that escape the bundle directory, and never raises on malformed data: bad lines are
skipped and reported as data-quality notes, because bundles are untrusted input.
"""
from __future__ import annotations

import csv
import io
import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

MAX_FILE_BYTES = 5 * 1024 * 1024
# One log message or ticket body longer than this is almost always a dump (stack trace, payload);
# keeping the head is enough to read it and keeps every scan (masking, injection checks) fast.
MAX_FIELD_CHARS = 20000


def _cap_fields(obj: dict) -> tuple[dict, int]:
    cut = 0
    out = {}
    for k, v in obj.items():
        if isinstance(v, str) and len(v) > MAX_FIELD_CHARS:
            v = v[:MAX_FIELD_CHARS] + f" ...[truncated {len(v) - MAX_FIELD_CHARS} chars]"
            cut += 1
        out[k] = v
    return out, cut

KNOWN_SOURCES = {
    "signal": "signal.json",
    "alerts": "alerts.jsonl",
    "logs": "logs.jsonl",
    "metrics": "metrics.jsonl",
    "runs": "runs.jsonl",
    "lineage": "lineage.json",
    "changes": "changes.jsonl",
    "metadata": "metadata.json",
    "status": "status.jsonl",
    "past_incidents": "past_incidents.jsonl",
    "tickets": "tickets.jsonl",
    "repo": "repo",
    "config": "config",
    "source_data": "source_data",
}


class BundleError(Exception):
    pass


def has_signal(root: str | os.PathLike) -> bool:
    """A bundle starts from a structured signal.json or a free-text signal.txt."""
    r = Path(root)
    return (r / "signal.json").is_file() or (r / "signal.txt").is_file()


@dataclass
class Bundle:
    root: Path
    notes: list[str] = field(default_factory=list)
    _cache: dict[str, Any] = field(default_factory=dict)
    signal_text: str | None = None   # a free-text report given on the command line (not written anywhere)

    @classmethod
    def open(cls, path: str | os.PathLike, signal_text: str | None = None) -> "Bundle":
        root = Path(path).resolve()
        if not root.is_dir():
            raise BundleError(f"bundle directory not found: {root}")
        if not signal_text and not has_signal(root):
            raise BundleError(f"bundle has no signal.json or signal.txt: {root}")
        return cls(root=root, signal_text=(signal_text or None))

    @property
    def signal_origin(self) -> str:
        """structured (signal.json) or free_text (signal.txt / --signal-text)."""
        if self.signal_text or not (self.root / "signal.json").is_file():
            return "free_text"
        return "structured"

    # ------------------------------------------------------------------ paths
    def _safe_path(self, rel: str) -> Path:
        rel = str(rel).replace("\\", "/").lstrip("/")
        p = (self.root / rel).resolve()
        if p != self.root and self.root not in p.parents:
            raise BundleError(f"path escapes bundle: {rel}")
        return p

    def has(self, source: str) -> bool:
        """True when the source exists *and holds data*: an empty file is no evidence of anything."""
        name = KNOWN_SOURCES.get(source, source)
        p = self._safe_path(name)
        if p.is_file():
            return p.stat().st_size > 3  # more than a BOM / "{}" / blank line
        if p.is_dir():
            return any(c.is_file() and c.stat().st_size > 0 for c in p.rglob("*"))
        return False

    def available_sources(self) -> dict[str, bool]:
        return {k: self.has(k) for k in KNOWN_SOURCES}

    def _read_text(self, p: Path) -> str:
        size = p.stat().st_size
        # utf-8-sig: tolerate a byte-order mark (files saved by Windows editors/Excel); bad bytes are replaced
        with open(p, "r", encoding="utf-8-sig", errors="replace") as fh:  # read-only
            text = fh.read(MAX_FILE_BYTES)
        if size > MAX_FILE_BYTES:
            self.notes.append(f"{p.name} truncated at {MAX_FILE_BYTES} bytes")
        return text

    # --------------------------------------------------------------- loaders
    def _json(self, name: str, default: Any) -> Any:
        if name in self._cache:
            return self._cache[name]
        p = self._safe_path(name)
        val = default
        if p.is_file():
            try:
                val = json.loads(self._read_text(p))
            except json.JSONDecodeError as exc:
                self.notes.append(f"{name}: invalid JSON ({exc.msg} at line {exc.lineno})")
        self._cache[name] = val
        return val

    def _jsonl(self, name: str) -> list[dict]:
        if name in self._cache:
            return self._cache[name]
        p = self._safe_path(name)
        rows: list[dict] = []
        if p.is_file():
            bad = capped = 0
            for line in self._read_text(p).splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                    if isinstance(obj, dict):
                        if len(line) > MAX_FIELD_CHARS:
                            obj, cut = _cap_fields(obj)
                            capped += cut
                        rows.append(obj)
                    else:
                        bad += 1
                except (json.JSONDecodeError, RecursionError):
                    bad += 1
            if bad:
                self.notes.append(f"{name}: skipped {bad} malformed line(s)")
            if capped:
                self.notes.append(f"{name}: {capped} oversized field(s) truncated to {MAX_FIELD_CHARS} characters")
        self._cache[name] = rows
        return rows

    @property
    def manifest(self) -> dict:
        m = self._json("manifest.json", {})
        return m if isinstance(m, dict) else {}

    @property
    def bundle_id(self) -> str:
        return str(self.manifest.get("bundle_id") or self.root.name)

    @property
    def signal(self) -> dict:
        if self.signal_origin == "free_text":
            return self._free_text_signal()
        s = self._json("signal.json", {})
        if not isinstance(s, dict):
            raise BundleError("signal.json must be a JSON object")
        return s

    def _free_text_signal(self) -> dict:
        if "__free_text_signal" in self._cache:
            return self._cache["__free_text_signal"]
        from .analysis.freetext import signal_from_text
        from .analysis.lineage import LineageGraph
        text = self.signal_text
        if not text:
            text = self.read_file("signal.txt") if (self.root / "signal.txt").is_file() else ""
        if not str(text).strip():
            raise BundleError("the free-text incident report is empty")
        g = LineageGraph.from_dict(self.lineage())
        times = [str(r.get(k)) for r in self.alerts() + self.tickets() for k in ("fired_at", "created_at", "ts")
                 if r.get(k)]
        s = signal_from_text(text, self.lineage(), self.manifest, times,
                             upstream_of=lambda n: set(g.upstream(n)) if n in g.nodes else set())
        self._cache["__free_text_signal"] = s
        return s

    def alerts(self) -> list[dict]:
        return self._jsonl("alerts.jsonl")

    def logs(self) -> list[dict]:
        return self._jsonl("logs.jsonl")

    def metrics(self) -> list[dict]:
        return self._jsonl("metrics.jsonl")

    def runs(self) -> list[dict]:
        return self._jsonl("runs.jsonl")

    def changes(self) -> list[dict]:
        return self._jsonl("changes.jsonl")

    def status_events(self) -> list[dict]:
        return self._jsonl("status.jsonl")

    def past_incidents(self) -> list[dict]:
        return self._jsonl("past_incidents.jsonl")

    def tickets(self) -> list[dict]:
        return self._jsonl("tickets.jsonl")

    def lineage(self) -> dict:
        lin = self._json("lineage.json", {"nodes": [], "edges": []})
        if not isinstance(lin, dict):
            return {"nodes": [], "edges": []}
        lin.setdefault("nodes", [])
        lin.setdefault("edges", [])
        return lin

    def metadata(self) -> dict:
        md = self._json("metadata.json", {})
        return md if isinstance(md, dict) else {}

    # ----------------------------------------------------------- file trees
    def list_files(self, subdir: str) -> list[str]:
        base = self._safe_path(subdir)
        if not base.is_dir():
            return []
        out = []
        for p in sorted(base.rglob("*")):
            if p.is_file():
                out.append(p.relative_to(self.root).as_posix())
        return out

    def read_file(self, rel: str) -> str:
        p = self._safe_path(rel)
        if not p.is_file():
            raise BundleError(f"file not found in bundle: {rel}")
        return self._read_text(p)

    def read_csv(self, rel: str, limit: int | None = None) -> tuple[list[str], list[dict]]:
        text = self.read_file(rel)
        reader = csv.DictReader(io.StringIO(text))
        rows = []
        for i, row in enumerate(reader):
            if limit is not None and i >= limit:
                break
            rows.append(row)
        return list(reader.fieldnames or []), rows

    def all_repo_and_config_files(self) -> list[str]:
        return self.list_files("repo") + self.list_files("config")
