"""Human-readable renderings of an approval package: Markdown and a self-contained HTML page.

The HTML puts the decision on one screen (what broke, where, why, what to change, how sure, what is
missing); the evidence, hypotheses, timeline and guardrails follow in expandable sections.
"""
from __future__ import annotations

import html
import json

E = html.escape


def _ev_links(ids) -> str:
    return " ".join(f'<a class="ev" href="#{E(i)}">{E(i)}</a>' for i in (ids or []))


def _ev_md(ids) -> str:
    return ", ".join(f"`{i}`" for i in (ids or [])) or "—"


def _li(items) -> str:
    return "".join(f"<li>{E(str(x))}</li>" for x in items or []) or "<li class='muted'>—</li>"


def _sev_why(sev: dict) -> str:
    return sev.get("rationale") or "; ".join(str(f) for f in sev.get("factors", []))


def _signal_line(pkg: dict) -> str:
    sig = pkg.get("input_signal") or {}
    if sig.get("origin") == "free_text":
        d = sig.get("derived_from_text") or {}
        return (f"free-text report ({sig.get('source')}): \"{str(sig.get('report_text') or '')[:300]}\" "
                f"— component {d.get('component')}; time {d.get('fired_at')}")
    return f"monitoring signal ({sig.get('source') or 'signal.json'})"


def render_markdown(pkg: dict) -> str:
    s, d, r, det = pkg["summary"], pkg["diagnosis"], pkg["recommendation"], pkg["detection"]
    c = d["confidence"]
    L = [f"# {s['headline']}", "",
         f"**Package** `{pkg['package_id']}` · **Incident** `{pkg['incident_id']}` · **Status** `{pkg['status']}` · "
         f"generated {pkg['generated_at']}", "",
         "> The agent has stopped at the human approval gate. Nothing has been changed. "
         f"Recommendation status: **{s['change_status']}**.", "",
         "## Summary", "",
         "| | |", "|---|---|",
         f"| Initial signal | {_signal_line(pkg)} |",
         f"| Verdict | {s['verdict']} |",
         f"| Severity | {s['severity']} — {_sev_why(det['severity'])} |",
         f"| Failure class | {d['failure_class'].get('name')} ({d['failure_class'].get('domain', '')}) |",
         f"| What broke | {s['what_broke']} |",
         f"| Where (root cause component) | {s['where']} |",
         f"| First affected component | {d['first_affected_component']['component']} (onset {d['first_affected_component']['onset']}) |",
         f"| Why | {s['why']} |",
         f"| What to change | {s['what_to_change']} |",
         f"| Confidence | **{c['score']:.2f} ({c['level']})** — {c.get('explanation', '')} |", ""]
    if d.get("insufficient_evidence"):
        L += ["> **Evidence is insufficient for a confident root cause.** " + d.get("evidence_assessment", ""), ""]
    if d.get("missing_evidence"):
        L += ["### Missing evidence", ""] + [f"- {m}" for m in d["missing_evidence"]] + [""]
    es = d.get("evidence_status")
    if es:
        L += ["### Evidence status: confirmed, assumed, unavailable", "",
              "**Confirmed findings** (each backed by retrieved evidence)", ""]
        L += [f"- {x['finding']} [{_ev_md(x.get('evidence'))}]" for x in es.get("confirmed_findings", [])] or ["- none"]
        L += ["", "**Assumptions** (not verified by the agent)", ""] + [f"- {x}" for x in es.get("assumptions", [])]
        if es.get("open_alternatives"):
            L += ["", "**Alternatives not ruled out**", ""] + [f"- {x['hypothesis']} ({x['status']}, {x['score']})"
                                                             for x in es["open_alternatives"]]
        L += ["", f"**Sources read:** {', '.join(es.get('available_sources', [])) or 'none'}  ",
              f"**Sources not available:** {', '.join(es.get('unavailable_sources', [])) or 'none'}", ""]
    L += ["## Root cause and causal chain", "", f"**Root cause:** {d['root_cause'].get('statement')}  ",
          f"Change: `{d['root_cause'].get('change_id')}` · evidence {_ev_md(d['root_cause'].get('evidence'))}", ""]
    for st in d.get("causal_chain", []):
        q = f' — "{st["quote"]}"' if st.get("quote") else ""
        L.append(f"{st.get('step')}. **{st.get('role')}** `{st.get('component')}` {st.get('ts') or ''}: {st.get('claim')}{q} "
                 f"[{_ev_md(st.get('evidence'))}]" + (" **(UNSUPPORTED — removed)**" if st.get("unsupported") else ""))
    L += ["", "## Recommendation (PROPOSED — NOT APPLIED)", "", f"**{r.get('kind')}**: {r.get('summary')}", "",
          "**Actions**", ""] + [f"1. {a}" for a in r.get("actions", [])]
    if r.get("proposed_patch"):
        L += ["", f"**Proposed patch** ({r['proposed_patch']['label']}): {r['proposed_patch']['description']}", "",
              "```diff", r["proposed_patch"]["diff"].rstrip(), "```"]
    L += ["", "**Risks**", ""] + [f"- {x}" for x in r.get("risks", [])]
    imp = r.get("impact", {})
    L += ["", f"**Impact / blast radius:** {imp.get('description', '')}" + (f" — consumers: {', '.join(imp.get('consumers', []))}" if imp.get("consumers") else "")]
    L += ["", "**Validation**", ""] + [f"- {x}" for x in r.get("validation", [])]
    L += ["", "**Rollback**", ""] + [f"- {x}" for x in r.get("rollback", [])]
    L += ["", "## Detection", "", f"- Verdict: {det['verdict']} (incident score {det['real_score']}, false-alarm score {det['false_alarm_score']})"]
    for x in det.get("signals_for_incident", []):
        L.append(f"  - for incident: {x['feature']} {x.get('detail') or ''}")
    for x in det.get("signals_for_false_alarm", []):
        L.append(f"  - for false alarm: {x['feature']} {x.get('detail') or ''}")
    L.append(f"- Grouped alerts: {', '.join(str(a['alert_id']) for a in det.get('grouped_alerts', [])) or '—'}")
    L.append(f"- Unrelated alerts (not grouped): {', '.join(str(a['alert_id']) for a in det.get('unrelated_alerts', [])) or '—'}")
    L += ["", "## Hypotheses considered", "", "| Hypothesis | Status | Score | Located at | Evidence |", "|---|---|---|---|---|"]
    for h in d.get("hypotheses", []):
        L.append(f"| {h['id']} | {h['status']} | {h['score']:.2f} | {h.get('cause_component') or '—'} {h.get('change_id') or ''} | {_ev_md(sorted({x['evidence'] for x in h.get('supporting', []) if x.get('evidence')})[:6])} |")
    L += ["", "## Timeline", ""]
    for t in d.get("timeline", []):
        L.append(f"- `{t['ts']}` {t['kind']}{' (SUSPECT)' if t.get('suspect') else ''} — {t['text']} [{_ev_md(t.get('evidence'))}]")
    g = pkg["guardrails"]
    L += ["", "## Guardrails", "",
          f"- Read-only: {g['read_only']['enforcement']}; write attempts blocked: {g['read_only']['write_attempts_blocked']}",
          *([f"- Bundle fingerprint (SHA-256 over {fp['files']} files): before `{fp['sha256_before'][:16]}…` after "
             f"`{fp['sha256_after'][:16]}…` — {'unchanged (read-only verified)' if fp['unchanged'] else 'CHANGED'}"]
            if (fp := g['read_only'].get('bundle_fingerprint')) else []),
          f"- Redactions: {json.dumps(g['redactions'])}",
          f"- Prompt-injection flags: {len(g['prompt_injection_flags'])}"]
    for f in g["prompt_injection_flags"][:10]:
        L.append(f"  - `{f['evidence']}` ({f['source']}): {f['rule']} — \"{f['snippet']}\" → treated as data, not followed")
    gr = g["grounding"]
    L.append(f"- Evidence grounding: {gr['claims_supported']}/{gr['claims_checked']} claims verified; unsupported: {len(gr['unsupported_claims'])}")
    u = pkg["usage"]
    L += ["", "## Usage", "", f"- Tool calls: {u['tool_calls']} · LLM calls: {u['llm_calls']} · tokens in/out: "
          f"{u['input_tokens']}/{u['output_tokens']} · wall clock: {u.get('wall_clock_seconds')}s",
          f"- Compute: {_compute(u)}",
          f"- Agent: {pkg['agent']['name']} {pkg['agent']['version']} mode={pkg['agent']['mode']} model={pkg['agent']['model']}",
          "", "## Evidence index", ""]
    for e in pkg["evidence"]:
        L.append(f"- `{e['id']}` {'**cited** ' if e.get('cited') else ''}{e['tool']} — {e['title']} (sha256 {e['sha256'][:12]})")
    L += ["", "---", "Decide with: `python -m sentinel decide " + pkg["incident_id"] + " approve|reject|more --by <name> --note \"...\"`"]
    return "\n".join(L) + "\n"


def _compute(u: dict) -> str:
    c = u.get("compute") or {}
    if not c:
        return "not recorded"
    mem = c.get("process_peak_memory_mb")
    return (f"CPU {c.get('cpu_seconds')} s · process peak memory {mem if mem is not None else 'n/a'} MB · "
            f"{c.get('cpu_count')} CPUs · Python {c.get('python')} on {c.get('platform')}")


CSS = """
:root{--bg:#f7f7f5;--card:#fff;--ink:#1d1d1f;--mut:#6b6b70;--line:#e3e3df;--hi:#b3261e;--med:#a15c00;--lo:#5b5b60;--ok:#1b6e3a;--acc:#2b4acb}
*{box-sizing:border-box}body{margin:0;font:15px/1.5 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;background:var(--bg);color:var(--ink)}
main{max-width:1100px;margin:0 auto;padding:28px 20px 80px}h1{font-size:22px;margin:0 0 6px}h2{font-size:17px;margin:28px 0 10px}
.meta{color:var(--mut);font-size:13px}.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:16px 18px;margin:14px 0}
.gate{border-left:4px solid var(--acc)}.grid{display:grid;grid-template-columns:200px 1fr;gap:6px 16px}.grid div:nth-child(odd){color:var(--mut)}
.pill{display:inline-block;padding:1px 9px;border-radius:99px;font-size:12px;font-weight:600;border:1px solid currentColor}
.high{color:var(--ok)}.medium{color:var(--med)}.low{color:var(--hi)}.warn{background:#fff4e5;border-color:#f0c27a}
a.ev{font:12px ui-monospace,Consolas,monospace;background:#eef0fb;color:var(--acc);padding:0 5px;border-radius:4px;text-decoration:none;margin-right:3px}
details{background:var(--card);border:1px solid var(--line);border-radius:10px;margin:10px 0;padding:10px 16px}summary{cursor:pointer;font-weight:600}
pre{background:#f2f2ef;border-radius:6px;padding:10px;overflow:auto;font-size:12.5px;white-space:pre-wrap;word-break:break-word}
table{border-collapse:collapse;width:100%;font-size:13.5px}td,th{border-bottom:1px solid var(--line);padding:6px 8px;text-align:left;vertical-align:top}
.muted{color:var(--mut)}.chain li{margin:6px 0}.bad{color:var(--hi);font-weight:600}.label{font:600 11px system-ui;letter-spacing:.06em;text-transform:uppercase;color:var(--hi)}
.btns button{font:600 14px system-ui;padding:8px 16px;margin:4px 8px 4px 0;border-radius:8px;border:1px solid var(--line);cursor:pointer;background:#fff}
.btns .a{background:var(--ok);color:#fff;border-color:var(--ok)}.btns .r{background:var(--hi);color:#fff;border-color:var(--hi)}
textarea,input{width:100%;font:14px system-ui;padding:8px;border:1px solid var(--line);border-radius:8px;margin:4px 0}
"""


def render_html(pkg: dict, interactive: bool = False) -> str:
    s, d, r, det, g = pkg["summary"], pkg["diagnosis"], pkg["recommendation"], pkg["detection"], pkg["guardrails"]
    c = d["confidence"]
    lvl = c["level"]
    rc = d["root_cause"]
    gate = pkg["approval_gate"]
    o = [f"<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
         f"<title>{E(pkg['incident_id'])} — approval package</title><style>{CSS}</style></head><body><main>",
         f"<div class='meta'>{E(pkg['package_id'])} · generated {E(pkg['generated_at'])} · status <b>{E(pkg['status'])}</b></div>",
         f"<h1>{E(s['headline'])}</h1>"]
    if d.get("insufficient_evidence"):
        o.append(f"<div class='card warn'><b>Evidence is insufficient for a confident root cause.</b> {E(d.get('evidence_assessment', ''))}</div>")
    o.append("<div class='card'><div class='grid'>")
    rows = [("Initial signal", E(_signal_line(pkg)) + " " + _ev_links([(pkg.get("input_signal") or {}).get("evidence")]
                                                               if (pkg.get("input_signal") or {}).get("evidence") else [])),
            ("Verdict", E(s["verdict"])),
            ("Severity", f"<b>{E(s['severity'])}</b> <span class='muted'>{E(_sev_why(det['severity']))}</span>"),
            ("Failure class", E(f"{d['failure_class'].get('name')} · {d['failure_class'].get('domain', '')}")),
            ("What broke", E(s["what_broke"]) + " " + _ev_links(d["symptom"].get("evidence"))),
            ("First affected", E(f"{d['first_affected_component']['component']} (onset {d['first_affected_component']['onset']})")
             + " " + _ev_links(d["first_affected_component"].get("evidence"))),
            ("Root cause", f"<b>{E(str(s['where']))}</b>" + (f" · change <code>{E(str(rc.get('change_id')))}</code>" if rc.get("change_id") else "")),
            ("Why", E(str(s["why"])) + " " + _ev_links(rc.get("evidence"))),
            ("What to change", f"<span class='label'>Proposed — not applied</span><br>{E(str(s['what_to_change']))}"),
            ("Confidence", f"<span class='pill {lvl}'>{c['score']:.2f} · {E(lvl)}</span> <span class='muted'>{E(c.get('explanation', ''))}</span>")]
    for k, v in rows:
        o.append(f"<div>{k}</div><div>{v}</div>")
    o.append("</div></div>")
    if d.get("missing_evidence"):
        o.append(f"<div class='card'><b>Missing evidence</b> (what would raise or lower confidence)<ul>{_li(d['missing_evidence'])}</ul></div>")
    es = d.get("evidence_status")
    if es:
        cf = "".join(f"<li>{E(str(x['finding']))} {_ev_links(x.get('evidence'))}</li>" for x in es.get("confirmed_findings", [])) \
            or "<li class='muted'>none</li>"
        alt = "".join(f"<li>{E(str(x['hypothesis']))} <span class='muted'>({E(str(x['status']))}, {x['score']})</span></li>"
                      for x in es.get("open_alternatives", []))
        o.append("<details><summary>Evidence status: confirmed findings, assumptions, unavailable sources</summary>"
                 f"<b>Confirmed findings</b> (each backed by retrieved evidence)<ul>{cf}</ul>"
                 f"<b>Assumptions</b> (not verified by the agent)<ul>{_li(es.get('assumptions'))}</ul>"
                 + (f"<b>Alternatives not ruled out</b><ul>{alt}</ul>" if alt else "")
                 + f"<p><b>Sources read</b>: {E(', '.join(es.get('available_sources', [])) or 'none')}<br>"
                 f"<b>Sources not available</b>: {E(', '.join(es.get('unavailable_sources', [])) or 'none')}</p></details>")

    # gate
    o.append("<div class='card gate'><b>Human approval gate.</b> The agent has stopped. It is read-only and cannot apply this change. "
             f"Decision: <b>{E(str(gate.get('decision') or 'pending'))}</b>"
             + (f" by {E(str(gate.get('decided_by')))} at {E(str(gate.get('decided_at')))}" if gate.get("decided_by") else ""))
    if interactive and not gate.get("decision"):
        o.append(f"""<form method='post' action='/decide/{E(pkg['incident_id'])}' class='btns'>
<input name='by' placeholder='Your name (required)' required>
<textarea name='note' rows='2' placeholder='Note. For "request more investigation", say what to examine.'></textarea>
<button class='a' name='decision' value='approve'>Approve</button><button class='r' name='decision' value='reject'>Reject</button>
<button name='decision' value='request_more_investigation'>Request more investigation (re-run with note)</button></form>""")
    elif not gate.get("decision"):
        o.append(f"<div class='muted'>Decide: <code>python -m sentinel decide {E(pkg['incident_id'])} approve|reject|more --by NAME --note TEXT</code> "
                 "or open <code>python -m sentinel serve</code>.</div>")
    o.append("</div>")

    # chain
    o.append("<h2>Causal chain</h2><div class='card'><ol class='chain'>")
    for st in d.get("causal_chain", []):
        q = f"<br><span class='muted'>“{E(st['quote'])}”</span>" if st.get("quote") else ""
        bad = " <span class='bad'>unsupported — removed</span>" if st.get("unsupported") else ""
        o.append(f"<li><b>{E(str(st.get('role')))}</b> · <code>{E(str(st.get('component')))}</code> "
                 f"<span class='muted'>{E(str(st.get('ts') or ''))}</span><br>{E(str(st.get('claim')))} {_ev_links(st.get('evidence'))}{q}{bad}</li>")
    o.append("</ol></div>")

    # recommendation
    o.append(f"<h2>Recommendation <span class='label'>{E(r.get('status', ''))}</span></h2><div class='card'>"
             f"<p><b>{E(str(r.get('kind')))}</b>: {E(str(r.get('summary')))} {_ev_links(r.get('evidence'))}</p>"
             f"<b>Actions</b><ol>{_li(r.get('actions'))}</ol>")
    if r.get("proposed_patch"):
        p = r["proposed_patch"]
        o.append(f"<b>Proposed patch</b> <span class='label'>{E(p['label'])}</span><div class='muted'>{E(p['description'])}</div><pre>{E(p['diff'])}</pre>")
    imp = r.get("impact", {})
    o.append(f"<b>Risks</b><ul>{_li(r.get('risks'))}</ul><b>Impact / blast radius</b><p>{E(imp.get('description', ''))}"
             + (f"<br><span class='muted'>consumers: {E(', '.join(imp.get('consumers', [])))}</span>" if imp.get("consumers") else "")
             + f"</p><b>Validation after the change</b><ul>{_li(r.get('validation'))}</ul><b>Rollback</b><ul>{_li(r.get('rollback'))}</ul>")
    if r.get("llm_notes"):
        o.append(f"<b>Investigator notes</b><p>{E(r['llm_notes'])}</p>")
    o.append("</div>")

    # expandable sections
    o.append("<h2>Supporting detail</h2>")
    o.append("<details><summary>Detection: real incident or false alarm, alert grouping</summary>"
             f"<p>Verdict <b>{E(det['verdict'])}</b> (incident score {det['real_score']}, false-alarm score {det['false_alarm_score']})</p><ul>")
    for x in det.get("signals_for_incident", []):
        o.append(f"<li>for incident: {E(x['feature'])} {E(str(x.get('detail') or ''))} {_ev_links(x.get('evidence'))}</li>")
    for x in det.get("signals_for_false_alarm", []):
        o.append(f"<li>for false alarm: {E(x['feature'])} {E(str(x.get('detail') or ''))} {_ev_links(x.get('evidence'))}</li>")
    o.append("</ul><table><tr><th>Grouped alert</th><th>Component</th><th>Fired</th><th></th></tr>")
    for a in det.get("grouped_alerts", []):
        o.append(f"<tr><td>{E(str(a['alert_id']))} {E(str(a.get('name') or ''))}</td><td>{E(str(a.get('component')))}</td><td>{E(str(a.get('fired_at')))}</td><td>{_ev_links([a['evidence']])}</td></tr>")
    o.append("</table>")
    if det.get("unrelated_alerts"):
        o.append("<p class='muted'>Not grouped (outside the lineage of the signal): "
                 + E(", ".join(f"{a['alert_id']} ({a['component']})" for a in det["unrelated_alerts"])) + "</p>")
    o.append("</details>")
    o.append("<details><summary>Hypotheses considered (supported / refuted / inconclusive)</summary><table>"
             "<tr><th>Hypothesis</th><th>Status</th><th>Score</th><th>Located at</th><th>For / against</th></tr>")
    for h in d.get("hypotheses", []):
        fa = "".join(f"<div>+ {E(x['reason'][:220])} {_ev_links([x['evidence']] if x.get('evidence') else [])}</div>" for x in h.get("supporting", [])[:5])
        fa += "".join(f"<div class='bad'>− {E(x['reason'][:220])} {_ev_links([x['evidence']] if x.get('evidence') else [])}</div>" for x in h.get("refuting", [])[:4])
        o.append(f"<tr><td><b>{E(h['id'])}</b><div class='muted'>{E(h['statement'])}</div></td><td>{E(h['status'])}</td>"
                 f"<td>{h['score']:.2f}</td><td>{E(str(h.get('cause_component') or '—'))} {E(str(h.get('change_id') or ''))}</td><td>{fa}</td></tr>")
    o.append("</table></details>")
    o.append("<details><summary>Timeline</summary><table>")
    for t in d.get("timeline", []):
        o.append(f"<tr><td><code>{E(str(t['ts']))}</code></td><td>{E(t['kind'])}{' <b>suspect</b>' if t.get('suspect') else ''}</td><td>{E(t['text'])}</td><td>{_ev_links(t.get('evidence'))}</td></tr>")
    o.append("</table></details>")
    inv = pkg["investigation"]
    o.append("<details><summary>Dependencies, suspect changes, loop-backs</summary>"
             f"<p><b>Upstream of signal</b>: {E(', '.join(inv['dependencies']['upstream']))}<br>"
             f"<b>Downstream</b>: {E(', '.join(inv['dependencies']['downstream']))}</p><table>"
             "<tr><th>Change</th><th>Type</th><th>Component</th><th>Time</th><th>Score (time × lineage × identifiers)</th></tr>")
    for ch in inv.get("ranked_changes", []):
        o.append(f"<tr><td>{E(ch['change_id'])} {_ev_links([ch['evidence_id']])}</td><td>{E(ch['type'])}</td><td>{E(str(ch['component']))}</td>"
                 f"<td>{E(str(ch['ts']))}</td><td>{ch['score']} ({ch['time_score']} / {ch['lineage_score']} / {ch['overlap_score']})</td></tr>")
    o.append("</table>")
    for lp in inv.get("loops", []):
        o.append(f"<p>Loop-back {lp['loop']}: {E(lp['reason'])} → confidence {lp.get('confidence_before')} → {lp.get('confidence_after')}</p>")
    if inv.get("llm_investigation", {}).get("narrative"):
        o.append(f"<p><b>Investigator narrative</b>: {E(inv['llm_investigation']['narrative'])}</p>")
    o.append("</details>")
    o.append(f"<details><summary>Guardrails: read-only, masking, prompt injection, grounding</summary>"
             f"<p>Read-only: {E(g['read_only']['enforcement'])}. Write attempts blocked: {g['read_only']['write_attempts_blocked']}.</p>"
             + (f"<p>Bundle fingerprint (SHA-256 over {fp['files']} files): before <code>{E(fp['sha256_before'][:16])}…</code> "
                f"after <code>{E(fp['sha256_after'][:16])}…</code> — "
                f"<b>{'unchanged: read-only verified' if fp['unchanged'] else 'CHANGED'}</b></p>"
                if (fp := g['read_only'].get('bundle_fingerprint')) else "")
             + f"<p>Masked values: {E(json.dumps(g['redactions']))}</p><table><tr><th>Injection attempt (treated as data)</th><th>Rule</th><th>Evidence</th></tr>")
    for f in g["prompt_injection_flags"]:
        o.append(f"<tr><td>“{E(f['snippet'])}”</td><td>{E(f['rule'])}</td><td>{_ev_links([f['evidence']])} {E(f['source'])}</td></tr>")
    gr = g["grounding"]
    o.append(f"</table><p>Grounding: {gr['claims_supported']}/{gr['claims_checked']} claims verified against retrieved evidence; "
             f"{len(gr['unsupported_claims'])} unsupported.</p>")
    for u in gr["unsupported_claims"]:
        o.append(f"<div class='bad'>unsupported: {E(str(u))}</div>")
    o.append("</details>")
    u = pkg["usage"]
    o.append(f"<details><summary>Usage and configuration</summary><p>Tool calls {u['tool_calls']} · LLM calls {u['llm_calls']} · "
             f"tokens in/out {u['input_tokens']}/{u['output_tokens']} · wall clock {u.get('wall_clock_seconds')} s<br>"
             f"Compute: {E(_compute(u))}</p>"
             f"<pre>{E(json.dumps(pkg['agent'], indent=1))}</pre></details>")
    o.append(f"<h2>Evidence ({len(pkg['evidence'])} items)</h2>")
    for e in pkg["evidence"]:
        flag = " ⚠ injection-flagged" if e.get("injection_flags") else ""
        o.append(f"<details id='{E(e['id'])}'><summary>{E(e['id'])} · {E(e['tool'])} · {E(e['title'])}"
                 f"{' · <b>cited</b>' if e.get('cited') else ''}{flag}</summary>"
                 f"<div class='muted'>args {E(json.dumps(e['args']))} · source {E(e['source'])} · sha256 {E(e['sha256'][:16])}</div>"
                 f"<pre>{E(e.get('content', ''))}</pre></details>")
    o.append("<script>if(location.hash){const d=document.querySelector(location.hash);if(d&&d.tagName==='DETAILS')d.open=true}"
             "document.querySelectorAll('a.ev').forEach(a=>a.addEventListener('click',()=>{const d=document.querySelector(a.getAttribute('href'));if(d)d.open=true}))</script>")
    o.append("</main></body></html>")
    return "".join(o)


def render_index(rows: list[dict]) -> str:
    o = [f"<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><title>Sentinel — incidents</title><style>{CSS}</style></head><body><main>",
         "<h1>Sentinel — incident approval queue</h1><p class='meta'>Every package stops at the human gate. Nothing has been applied.</p>",
         "<table><tr><th>Incident</th><th>Headline</th><th>Severity</th><th>Confidence</th><th>Gate</th><th>Tools / LLM</th></tr>"]
    for r in rows:
        o.append(f"<tr><td><a href='{E(r['href'])}'>{E(r['incident_id'])}</a></td><td>{E(r['headline'])}</td><td>{E(r['severity'])}</td>"
                 f"<td><span class='pill {E(r['level'])}'>{r['confidence']:.2f} {E(r['level'])}</span></td><td>{E(r['gate'])}</td>"
                 f"<td>{r['tool_calls']} / {r['llm_calls']}</td></tr>")
    o.append("</table></main></body></html>")
    return "".join(o)
