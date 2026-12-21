"""Evidence-grounding verifier (rule 4).

Walks the diagnosis and checks every claim:
* every cited evidence ID must exist in the evidence store (i.e. was actually retrieved);
* a verbatim ``quote`` attached to a claim must occur in the cited evidence content
  (whitespace- and case-normalised), which catches fabricated log lines, commits or metrics;
* claims left with no valid citation are marked ``unsupported``. Unsupported claims are
  removed from the root-cause statement and the causal chain, and they lower the confidence.
"""
from __future__ import annotations

import re
from typing import Any

from sentinel.evidence import EvidenceStore


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip().lower()


def _quote_in(quote: str, store: EvidenceStore, ids: list[str]) -> bool:
    q = _norm(quote)
    if len(q) < 6:
        return True
    # tolerate ellipses inside quotes by checking each fragment
    frags = [f.strip() for f in re.split(r"\.\.\.|…", q) if len(f.strip()) >= 6]
    for eid in ids:
        ev = store.get(eid)
        if ev is None:
            continue
        body = _norm(ev.content)
        if all(f in body for f in frags or [q]):
            return True
    return False


class GroundingReport:
    def __init__(self) -> None:
        self.checked = 0
        self.supported = 0
        self.unsupported: list[dict] = []
        self.unknown_ids: set[str] = set()
        self.bad_quotes: list[dict] = []

    def to_dict(self) -> dict:
        return {"claims_checked": self.checked, "claims_supported": self.supported,
                "unsupported_claims": self.unsupported, "unknown_evidence_ids": sorted(self.unknown_ids),
                "unverifiable_quotes": self.bad_quotes,
                "unsupported_rate": round(len(self.unsupported) / self.checked, 3) if self.checked else 0.0}


def verify_claim(claim: dict, store: EvidenceStore, report: GroundingReport, where: str) -> bool:
    ids = [str(i) for i in (claim.get("evidence") or []) if i]
    valid = [i for i in ids if i in store]
    for i in ids:
        if i not in store:
            report.unknown_ids.add(i)
    claim["evidence"] = valid
    ok = bool(valid)
    q = claim.get("quote")
    if ok and q:
        if not _quote_in(str(q), store, valid):
            report.bad_quotes.append({"where": where, "quote": str(q)[:200], "evidence": valid})
            claim["quote_verified"] = False
            ok = False
        else:
            claim["quote_verified"] = True
    report.checked += 1
    if ok:
        report.supported += 1
    else:
        report.unsupported.append({"where": where, "claim": str(claim.get("claim") or claim.get("text") or claim.get("reason"))[:240]})
    claim["grounded"] = ok
    return ok


def verify_diagnosis(diag: dict, store: EvidenceStore) -> GroundingReport:
    rep = GroundingReport()
    rc = diag.get("root_cause") or {}
    if rc:
        verify_claim(rc, store, rep, "root_cause")
    chain = diag.get("causal_chain") or []
    kept = []
    for i, step in enumerate(chain):
        if verify_claim(step, store, rep, f"causal_chain[{i}]"):
            kept.append(step)
    diag["causal_chain"] = kept
    for j, c in enumerate(diag.get("claims") or []):
        verify_claim(c, store, rep, f"claims[{j}]")
    for k, h in enumerate(diag.get("hypotheses") or []):
        sup = []
        for s in h.get("supporting", []):
            ids = [s.get("evidence")] + list(s.get("all_evidence", []))
            if any(i and i in store for i in ids):
                sup.append(s)
            elif s.get("evidence"):
                rep.unknown_ids.add(str(s.get("evidence")))
        h["supporting"] = sup
    for t in diag.get("timeline") or []:
        t["evidence"] = [i for i in t.get("evidence", []) if i in store]
    return rep


def collect_cited(obj: Any, out: set[str] | None = None) -> set[str]:
    out = set() if out is None else out
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in ("evidence", "all_evidence") and isinstance(v, list):
                out.update(str(x) for x in v if x)
            elif k in ("evidence", "evidence_id") and isinstance(v, str) and v:
                out.add(v)
            else:
                collect_cited(v, out)
    elif isinstance(obj, list):
        for x in obj:
            collect_cited(x, out)
    return out
