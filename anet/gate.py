"""Human approval gate.

The agent never applies anything. This module only records a human decision next to the
package (decision.json + an updated copy of the package). It has no function that changes any
investigated system. "request_more_investigation" re-runs the investigation, with the
reviewer's note as guidance, and produces a new package that again stops at the gate.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

DECISIONS = {"approve": "approve", "approved": "approve", "reject": "reject", "rejected": "reject",
             "more": "request_more_investigation", "request_more_investigation": "request_more_investigation",
             "investigate": "request_more_investigation"}

STATUS = {"approve": "APPROVED_FOR_HUMAN_EXECUTION", "reject": "REJECTED",
          "request_more_investigation": "MORE_INVESTIGATION_REQUESTED"}


def record_decision(out_dir: Path, decision: str, by: str, note: str = "") -> dict:
    decision = DECISIONS.get(decision.strip().lower())
    if not decision:
        raise ValueError("decision must be approve, reject or more")
    if not by or not by.strip():
        raise ValueError("a reviewer name is required (--by)")
    pkg_path = out_dir / "approval_package.json"
    pkg = json.loads(pkg_path.read_text(encoding="utf-8"))
    if pkg["approval_gate"].get("decision"):
        raise ValueError(f"package already decided: {pkg['approval_gate']['decision']} by {pkg['approval_gate']['decided_by']}")
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    record = {"package_id": pkg["package_id"], "incident_id": pkg["incident_id"], "decision": decision,
              "decided_by": by.strip(), "decided_at": now, "note": note,
              "recommendation_status": "PROPOSED — NOT APPLIED (execution, if approved, is done by humans "
                                       "through the normal change process)"}
    hist = out_dir / "decisions.jsonl"
    with open(hist, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(record) + "\n")
    (out_dir / "decision.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
    pkg["approval_gate"].update({"state": "decided", "decision": decision, "decided_by": record["decided_by"],
                                 "decided_at": now, "note": note})
    pkg["status"] = STATUS[decision]
    pkg_path.write_text(json.dumps(pkg, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    return record
