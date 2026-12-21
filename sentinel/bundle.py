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


@dataclass
class Bundle:
    root: Path
    notes: list[str] = field(default_factory=list)
    _cache: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def open(cls, path: str | os.PathLike) -> "Bundle":
        root = Path(path).resolve()
        if not root.is_dir():
            raise BundleError(f"bundle directory not found: {root}")
        if not (root / "signal.json").is_file():
            raise BundleError(f"bundle has no signal.json: {root}")
        return cls(root=root)

    # ------------------------------------------------------------------ paths
    def _safe_path(self, rel: str) -> Path:
        rel = str(rel).replace("\\", "/").lstrip("/")
        p = (self.root / rel).resolve()
        if p != self.root and self.root not in p.parents:
            raise BundleError(f"path escapes bundle: {rel}")
        return p

    def has(self, source: str) -> bool:
        name = KNOWN_SOURCES.get(source, source)
        return self._safe_path(name).exists()

    def available_sources(self) -> dict[str, bool]:
        return {k: self.has(k) for k in KNOWN_SOURCES}

    def _read_text(self, p: Path) -> str:
        size = p.stat().st_size
        with open(p, "r", encoding="utf-8", errors="replace") as fh:  # read-only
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
            bad = 0
            for line in self._read_text(p).splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                    if isinstance(obj, dict):
                        rows.append(obj)
                    else:
                        bad += 1
                except json.JSONDecodeError:
                    bad += 1
            if bad:
                self.notes.append(f"{name}: skipped {bad} malformed line(s)")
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
        s = self._json("signal.json", {})
        if not isinstance(s, dict):
            raise BundleError("signal.json must be a JSON object")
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
