# Research notes: what the state of the art says, and what Sentinel borrows

There are no published winners or repos for earlier editions of this challenge; it appears to be
the first edition of the "Self-Healing Platform" track. The design therefore builds on public
research and on open-source and industry RCA agents. Items marked (unverified) were not
re-checked against a primary source.

## Systems and papers

| Source | Key idea | What Sentinel takes from it |
|---|---|---|
| HolmesGPT (CNCF sandbox) https://github.com/HolmesGPT/holmesgpt | Read-only toolsets and runbooks declared as data | Read-only tool registry; playbooks as TOML data |
| Flow-of-Action (WWW'25) https://arxiv.org/abs/2502.08224 | SOPs constrain the agent; 64% accuracy vs 35.5% for plain ReAct | One playbook (SOP) per failure class, selected dynamically, plus a generic fallback |
| RCACopilot (EuroSys'24) https://arxiv.org/abs/2305.15778 | Per-alert collection handlers; retrieval of similar past incidents | Playbook probes as collection plans; `search_past_incidents` tool |
| RCAgent (CIKM'24) https://arxiv.org/abs/2310.16340 | ReAct controller with expert tools; self-consistency | LLM investigator over typed tools; agreement between deterministic and LLM verdicts |
| OpenRCA (ICLR'25) https://github.com/microsoft/OpenRCA | Frontier agents reach about 11% on raw-telemetry RCA | Deterministic pre-analysers summarise telemetry so the LLM never reads raw dumps |
| ITBench (ICML'25) https://arxiv.org/abs/2502.05352 | SRE scenarios solved about 11–14% of the time | Expect failure; make honest abstention a first-class outcome |
| DataTrace (arXiv 2611.18926) | 18% of correct answers were not supported by inspected evidence | Grade the evidence path: a deterministic citation and quote verifier, with the unsupported-claim rate reported |
| Kim et al. 2602.09937 | Most common failures: hallucinated data interpretation, incomplete exploration | Mandatory probe coverage per hypothesis before diagnosis; loop back when coverage is thin |
| Gopal & Krishnan 2607.13548 | The earliest-onset criterion carries a lot of value; a rigid 5-step procedure did not help | Earliest anomalous upstream component = first affected; flexible LLM loop on top of the playbook |
| PACE-LM (FSE'24) https://arxiv.org/abs/2309.05833 | Two-stage confidence: is the evidence sufficient? then is the candidate right? | Confidence = evidence sufficiency × hypothesis support × margin, blended with the LLM's own estimate and capped by grounding |
| MagmaScope (ICSE-SEIP'26) | Rank recent changes, then the LLM reasons over the top-k | `correlate.py` change ranking (time, lineage distance, identifier overlap); top-k is given to the LLM |
| Datadog Bits AI SRE | Hypothesis tree: validated / invalidated / inconclusive | Each hypothesis ends `confirmed` / `refuted` / `inconclusive` with evidence for and against |
| AWS AirGuard | Deterministic rule evaluator plus LLM reasoning | Hybrid: a deterministic evidence-scoring reasoner always runs; the LLM refines it |
| Atlan lineage RCA | Most-upstream node whose change or failure aligns with the symptom | Upstream walk over lineage to localise the cause |
| Spotlighting (arXiv 2403.14720) | Delimiting and datamarking untrusted text cuts injection success from over 50% to under 2% | `<untrusted_data evidence_id=…>` wrapping, a regex detector, and flags in the package |
| CaMeL (arXiv 2503.18813) (unverified figures) | Privileged planner kept apart from quarantined data | The agent has no write capability at all, so an injection cannot cause an action |
| Presidio / detect-secrets | PII and secret detection | Regex and checksum redactor applied at the tool boundary, before any LLM call |

## Recurring pitfalls, and the countermeasure for each

* Hallucinated evidence → only gateway-created evidence IDs exist; quotes are verified verbatim.
* Anchoring on the first hypothesis → hypotheses from every plausible playbook are scored side by side; the margin over the runner-up feeds confidence.
* Early stopping → minimum probe coverage, and a loop back when confidence < 0.60.
* Overconfidence → confidence is computed from evidence; the LLM can lower it freely but raise it only within limits.
* Context bloat and cost → pre-analysers produce compact summaries; tool results are capped; budgets are enforced.
