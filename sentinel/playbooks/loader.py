"""Load and validate playbooks (TOML). See playbooks/README.md for the format."""
from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

VALID_REMEDIATION_KINDS = {"code_change", "config_change", "infra_change", "permission_change",
                           "data_correction", "wait", "escalate", "no_action"}
VALID_CAUSE_KINDS = {"change", "external", "source_data", "internal"}


class PlaybookError(Exception):
    pass


def _compile(pats: list[str], where: str) -> list[re.Pattern]:
    out = []
    for p in pats or []:
        try:
            out.append(re.compile(p, re.I))
        except re.error as exc:
            raise PlaybookError(f"{where}: invalid regex {p!r}: {exc}") from exc
    return out


@dataclass
class Probe:
    tool: str
    args: dict


@dataclass
class Remediation:
    kind: str
    summary: str
    actions: list[str]
    risks: list[str]
    validation: list[str]
    rollback: list[str]


@dataclass
class Hypothesis:
    id: str
    statement: str
    cause_kind: str
    change_types: list[str]
    support_patterns: list[re.Pattern]
    refute_patterns: list[re.Pattern]
    features: dict[str, float]
    refute_features: dict[str, float]
    missing_if_absent: list[str]
    probes: list[Probe]
    remediation: Remediation
    playbook_id: str = ""
    change_file_patterns: list[re.Pattern] = field(default_factory=list)
    # for a cause that is an asset rather than a change (an expired certificate, a quota): lineage nodes
    # whose id/type/description match these patterns are blamed, most upstream first
    cause_asset_patterns: list[re.Pattern] = field(default_factory=list)
    # for a hypothesis that *is* a mechanism (e.g. "a retention setting deleted data"): the blamed change must
    # show one of these change mechanisms (analysis/diffsem.py); otherwise it is treated as no change found
    required_mechanisms: list[str] = field(default_factory=list)

    @property
    def key(self) -> str:
        return f"{self.playbook_id}/{self.id}"


@dataclass
class Playbook:
    id: str
    name: str
    domain: str
    description: str
    classify_patterns: list[re.Pattern]
    hypotheses: list[Hypothesis]
    fallback: bool = False
    path: str = ""


def load_playbook(path: Path) -> Playbook:
    with open(path, "rb") as fh:
        d = tomllib.load(fh)
    pid = d.get("id")
    if not pid or not re.fullmatch(r"[a-z0-9_]+", pid):
        raise PlaybookError(f"{path.name}: missing or invalid 'id'")
    hyps = []
    for h in d.get("hypotheses", []):
        hid = h.get("id")
        if not hid:
            raise PlaybookError(f"{path.name}: hypothesis without id")
        where = f"{path.name}:{hid}"
        ck = h.get("cause_kind", "internal")
        if ck not in VALID_CAUSE_KINDS:
            raise PlaybookError(f"{where}: cause_kind must be one of {sorted(VALID_CAUSE_KINDS)}")
        r = h.get("remediation") or {}
        kind = r.get("kind", "escalate")
        if kind not in VALID_REMEDIATION_KINDS:
            raise PlaybookError(f"{where}: remediation.kind must be one of {sorted(VALID_REMEDIATION_KINDS)}")
        probes = []
        for p in h.get("probes", []) or []:
            if not p.get("tool"):
                raise PlaybookError(f"{where}: probe without tool")
            probes.append(Probe(tool=p["tool"], args=dict(p.get("args") or {})))
        hyps.append(Hypothesis(
            id=hid, statement=h.get("statement", hid), cause_kind=ck,
            change_types=[str(x).lower() for x in h.get("change_types", [])],
            support_patterns=_compile(h.get("support_patterns", []), where),
            refute_patterns=_compile(h.get("refute_patterns", []), where),
            features={str(k): float(v) for k, v in (h.get("features") or {}).items()},
            refute_features={str(k): float(v) for k, v in (h.get("refute_features") or {}).items()},
            missing_if_absent=list(h.get("missing_if_absent", [])),
            probes=probes,
            remediation=Remediation(kind=kind, summary=r.get("summary", ""), actions=list(r.get("actions", [])),
                                    risks=list(r.get("risks", [])), validation=list(r.get("validation", [])),
                                    rollback=list(r.get("rollback", []))),
            playbook_id=pid,
            change_file_patterns=_compile(h.get("change_file_patterns", []), where),
            cause_asset_patterns=_compile(h.get("cause_asset_patterns", []), where),
            required_mechanisms=[str(x) for x in h.get("required_mechanisms", [])],
        ))
    if not hyps:
        raise PlaybookError(f"{path.name}: at least one hypothesis is required")
    return Playbook(id=pid, name=d.get("name", pid), domain=d.get("domain", ""), description=d.get("description", ""),
                    classify_patterns=_compile((d.get("classify") or {}).get("patterns", []), path.name),
                    hypotheses=hyps, fallback=bool(d.get("fallback", False)), path=str(path))


@dataclass
class PlaybookRegistry:
    playbooks: dict[str, Playbook] = field(default_factory=dict)

    @classmethod
    def load(cls, extra_dirs: list[str] | None = None) -> "PlaybookRegistry":
        reg = cls()
        dirs = [Path(__file__).resolve().parent] + [Path(d) for d in (extra_dirs or [])]
        for d in dirs:
            for p in sorted(d.glob("*.toml")):
                pb = load_playbook(p)
                reg.playbooks[pb.id] = pb  # later dirs may override built-ins
        if not any(pb.fallback for pb in reg.playbooks.values()):
            raise PlaybookError("no fallback playbook (fallback = true) loaded")
        return reg

    def classes(self) -> list[Playbook]:
        return [pb for pb in self.playbooks.values() if not pb.fallback]

    def fallback(self) -> Playbook:
        return next(pb for pb in self.playbooks.values() if pb.fallback)

    def all_hypotheses(self) -> list[Hypothesis]:
        return [h for pb in self.playbooks.values() for h in pb.hypotheses]

    def get(self, pid: str) -> Playbook | None:
        return self.playbooks.get(pid)
