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
    L += ["", "---", "Decide with: `python -m anet decide " + pkg["incident_id"] + " approve|reject|more --by <name> --note \"...\"`"]
    return "\n".join(L) + "\n"


def _compute(u: dict) -> str:
    c = u.get("compute") or {}
    if not c:
        return "not recorded"
    mem = c.get("process_peak_memory_mb")
    return (f"CPU {c.get('cpu_seconds')} s · process peak memory {mem if mem is not None else 'n/a'} MB · "
            f"{c.get('cpu_count')} CPUs · Python {c.get('python')} on {c.get('platform')}")


CSS = """
:root{--bg:#f6f6f3;--card:#fff;--ink:#1b1f24;--mut:#5f6670;--line:#e2e1dc;--soft:#f0efea;
--red:#b42318;--redbg:#fdecea;--org:#b54708;--orgbg:#fff4e5;--yel:#7a5f00;--yelbg:#fdf6d8;--grn:#1a7f37;--grnbg:#e8f5ec;
--blu:#2457c5;--blubg:#eaf0fc;--gry:#5f6670;--grybg:#ececea}
*{box-sizing:border-box}
body{margin:0;font:15px/1.55 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;background:var(--bg);color:var(--ink)}
a{color:var(--blu)}
code,pre,.mono{font-family:ui-monospace,"Cascadia Code",Consolas,monospace}
code{font-size:13px;background:var(--soft);padding:1px 5px;border-radius:4px}
.top{position:sticky;top:0;z-index:5;background:#1b1f24;color:#fff}
.top .in{max-width:1180px;margin:0 auto;padding:10px 20px;display:flex;gap:16px;align-items:center;flex-wrap:wrap}
.top a{color:#dfe6f3;text-decoration:none;font-size:14px}.top a:hover{color:#fff;text-decoration:underline}
.top .brand{font-weight:700;letter-spacing:.02em;color:#fff;font-size:16px}
.top .sp{flex:1}.top .dim{color:#8f99a8;font-size:13px}
main{max-width:1180px;margin:0 auto;padding:22px 20px 80px}
h1{font-size:24px;line-height:1.3;margin:8px 0}
h2{font-size:19px;margin:34px 0 10px;scroll-margin-top:70px}
h3{font-size:12.5px;margin:0 0 8px;text-transform:uppercase;letter-spacing:.06em;color:var(--mut)}
.meta{color:var(--mut);font-size:13px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px 18px;margin:12px 0}
.grid2{display:grid;grid-template-columns:repeat(auto-fit,minmax(330px,1fr));gap:12px;margin:12px 0}
.grid4{display:grid;grid-template-columns:repeat(auto-fit,minmax(250px,1fr));gap:12px;margin:12px 0}
.grid22{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin:12px 0}
.grid2>.card,.grid4>.card,.grid22>.card{margin:0}
.badge{display:inline-block;padding:2px 10px;border-radius:99px;font-size:12px;font-weight:600;white-space:nowrap;margin-right:4px}
.b-red{background:var(--redbg);color:var(--red)}.b-org{background:var(--orgbg);color:var(--org)}.b-yel{background:var(--yelbg);color:var(--yel)}
.b-grn{background:var(--grnbg);color:var(--grn)}.b-blu{background:var(--blubg);color:var(--blu)}.b-gry{background:var(--grybg);color:var(--gry)}
.banner{border-radius:12px;padding:14px 18px;margin:14px 0;display:flex;gap:14px;align-items:center;flex-wrap:wrap}
.banner .grow{flex:1;min-width:260px}
.banner.pend{background:var(--blubg);border:1px solid #c7d5f5}.banner.ok{background:var(--grnbg);border:1px solid #b9dfc4}
.banner.no{background:var(--redbg);border:1px solid #f3c1bb}.banner.warn{background:var(--orgbg);border:1px solid #f0c27a}
.btn{display:inline-block;font:600 14px system-ui;padding:8px 16px;border-radius:8px;border:1px solid var(--line);background:#fff;color:var(--ink);cursor:pointer;text-decoration:none;margin:4px 8px 4px 0}
.btn.pri{background:var(--blu);border-color:var(--blu);color:#fff}.btn.a{background:var(--grn);border-color:var(--grn);color:#fff}.btn.r{background:var(--red);border-color:var(--red);color:#fff}
.bar{height:8px;background:var(--soft);border-radius:99px;overflow:hidden;margin:4px 0}.bar span{display:block;height:100%;border-radius:99px}
.lv-high{background:var(--grn)}.lv-medium{background:var(--org)}.lv-low{background:var(--red)}.lv-info{background:var(--blu)}
.big{font-size:38px;font-weight:700;line-height:1}
.label{display:inline-block;font:700 11px system-ui;letter-spacing:.06em;text-transform:uppercase;color:var(--red);background:var(--redbg);padding:2px 8px;border-radius:4px}
a.ev{font:12px ui-monospace,Consolas,monospace;background:var(--blubg);color:var(--blu);padding:1px 6px;border-radius:4px;text-decoration:none;margin-right:3px;white-space:nowrap}
.muted{color:var(--mut)}.bad{color:var(--red);font-weight:600}.good{color:var(--grn);font-weight:600}
ul,ol{padding-left:20px;margin:6px 0}li{margin:3px 0}
details{background:var(--card);border:1px solid var(--line);border-radius:12px;margin:10px 0;padding:10px 16px}
summary{cursor:pointer;font-weight:600}details[open]>summary{margin-bottom:8px}
pre{background:var(--soft);border-radius:8px;padding:10px 12px;overflow:auto;font-size:12.5px;white-space:pre-wrap;word-break:break-word;margin:6px 0}
table{border-collapse:collapse;width:100%;font-size:13.5px}td,th{border-bottom:1px solid var(--line);padding:7px 8px;text-align:left;vertical-align:top}th{color:var(--mut);font-weight:600}
.chain{list-style:none;padding:0;margin:0}
.chain li{position:relative;padding:0 0 18px 46px;margin:0}
.chain li:before{content:"";position:absolute;left:14px;top:30px;bottom:0;width:2px;background:var(--line)}
.chain li:last-child:before{display:none}
.chain .dot{position:absolute;left:0;top:0;width:30px;height:30px;border-radius:50%;background:var(--soft);border:2px solid var(--line);font:700 13px system-ui;display:flex;align-items:center;justify-content:center}
.chain .rc .dot{background:var(--red);border-color:var(--red);color:#fff}.chain .sy .dot{background:var(--org);border-color:var(--org);color:#fff}
.diff{background:#fbfbf9;border:1px solid var(--line);white-space:pre}.diff span{display:block}
.diff .add{background:#e6f4ea;color:#14532d}.diff .del{background:#fdecea;color:#7f1d1d}.diff .hd{color:var(--mut)}
.choices{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:10px;margin:10px 0 14px}
.choice{border:1px solid var(--line);border-radius:10px;padding:10px 12px;font-size:14px;background:#fcfcfa}
input[type=text],textarea,input[type=search]{width:100%;font:14px system-ui;padding:9px 10px;border:1px solid var(--line);border-radius:8px;margin:4px 0;background:#fff}
.chk{display:flex;gap:8px;align-items:flex-start;margin:10px 0;font-size:14px}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(165px,1fr));gap:12px;margin:16px 0}
.tile{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 16px}
.tile .n{font-size:28px;font-weight:700;line-height:1.1}.tile .t{color:var(--mut);font-size:13px}
.toolbar{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin:18px 0 8px}
.chipbtn{font:600 13px system-ui;padding:6px 12px;border-radius:99px;border:1px solid var(--line);background:#fff;cursor:pointer;color:var(--ink)}
.chipbtn.on{background:var(--ink);color:#fff;border-color:var(--ink)}
.toolbar input{max-width:280px;margin:0 0 0 auto}
.inc{display:grid;grid-template-columns:6px 1fr 250px;background:var(--card);border:1px solid var(--line);border-radius:12px;margin:10px 0;overflow:hidden;text-decoration:none;color:inherit}
.inc:hover{border-color:#aebbd3;box-shadow:0 2px 12px rgba(0,0,0,.06)}
.inc .stripe{background:#b8bcc2}.inc .body{padding:14px 16px}.inc .side{padding:14px 16px;border-left:1px solid var(--line);display:flex;flex-direction:column;gap:6px;justify-content:center}
.s-SEV1{background:var(--red)!important}.s-SEV2{background:var(--org)!important}.s-SEV3{background:#d4a72c!important}
.inc .hl{font-weight:600;margin:6px 0 4px}.kv{font-size:14px;color:var(--mut);margin:2px 0}.kv b{color:var(--ink);font-weight:600}
.chips span{display:inline-block;background:var(--soft);border-radius:6px;padding:1px 8px;margin:2px 4px 2px 0;font-size:13px}
.empty{text-align:center;padding:40px;color:var(--mut)}
@media (max-width:760px){.grid22{grid-template-columns:1fr}.inc{grid-template-columns:6px 1fr}.inc .side{grid-column:2;border-left:none;border-top:1px solid var(--line)}}
"""

ROLE_NAMES = {"root_cause": "Root cause", "first_failure": "First failure", "propagation": "Spread downstream",
              "symptom": "Symptom (what the alert saw)"}
LEVEL_HELP = {
    "high": "Strong, consistent evidence. Still check the fix, its validation and its rollback before approving.",
    "medium": "Likely, but not certain. Look at the alternatives and the missing evidence before deciding.",
    "low": "Not enough evidence for a firm answer. Treat the actions as conditional, or request more investigation.",
}
GATE_TEXT = {"approve": ("Approved", "b-grn"), "reject": ("Rejected", "b-red"),
             "request_more_investigation": ("More investigation requested", "b-org")}
AI_HELP = ("<b>AI model calls and tokens.</b> Anet's default engine is offline and deterministic, so both are 0 and no "
           "data left this machine. If you connect an AI model (for example <code>--provider anthropic</code> or "
           "<code>--provider ollama</code>), each request to the model is one AI call, and tokens are the pieces of text "
           "sent to and received from it, which is what model providers charge for.")


def _pct(x) -> int:
    try:
        return max(2, min(100, round(float(x) * 100)))
    except (TypeError, ValueError):
        return 2


def _meter(score, lvl: str) -> str:
    return f"<div class='bar'><span class='lv-{E(str(lvl))}' style='width:{_pct(score)}%'></span></div>"


def _verdict_badge(s: dict) -> str:
    if s.get("insufficient_evidence"):
        return "<span class='badge b-yel'>Inconclusive</span>"
    if s.get("verdict") == "false_alarm":
        return "<span class='badge b-gry'>False alarm</span>"
    return "<span class='badge b-red'>Incident</span>"


def _sev_badge(sev) -> str:
    sev = str(sev or "")
    cls = {"SEV1": "b-red", "SEV2": "b-org", "SEV3": "b-yel"}.get(sev[:4], "b-gry")
    return f"<span class='badge {cls}'>{E(sev)}</span>"


def _gate_badge(decision) -> str:
    if not decision or decision == "pending":
        return "<span class='badge b-blu'>Waiting for decision</span>"
    t, c = GATE_TEXT.get(decision, (str(decision), "b-gry"))
    return f"<span class='badge {c}'>{E(t)}</span>"


def _diff(text: str) -> str:
    out = []
    for line in str(text).splitlines():
        cls = "hd" if line.startswith(("+++", "---", "@@")) else "add" if line.startswith("+") else \
            "del" if line.startswith("-") else ""
        out.append(f"<span class='{cls}'>{E(line) or '&nbsp;'}</span>")
    return "<pre class='diff'>" + "".join(out) + "</pre>"


def _alt(x) -> str:
    if isinstance(x, dict):
        main = x.get("summary") or x.get("hypothesis") or x.get("statement") or x.get("kind") or json.dumps(x)
        extra = x.get("status") or x.get("why") or ""
        return f"{E(str(main))}" + (f" <span class='muted'>({E(str(extra))})</span>" if extra else "")
    return E(str(x))


def _topbar(links: list[tuple[str, str]], right: str = "") -> str:
    a = "".join(f"<a href='{E(h)}'>{t}</a>" for t, h in links)
    return f"<div class='top'><div class='in'><span class='brand'>Anet</span>{a}<span class='sp'></span>{right}</div></div>"


def render_html(pkg: dict, interactive: bool = False, nav: dict | None = None) -> str:
    s, d, r, det, g = pkg["summary"], pkg["diagnosis"], pkg["recommendation"], pkg["detection"], pkg["guardrails"]
    c = d["confidence"]
    lvl = c["level"]
    rc = d["root_cause"]
    gate = pkg["approval_gate"]
    inc = pkg["incident_id"]
    decision = gate.get("decision")
    served = bool(nav)
    home = "/" if served else "../index.html"
    links = [("← All incidents", home)]
    if served and nav.get("prev"):
        links.append(("‹ " + E(nav["prev"]), "/" + nav["prev"]))
    if served and nav.get("next"):
        links.append((E(nav["next"]) + " ›", "/" + nav["next"]))
    links += [("Summary", "#summary"), ("Decision", "#decision"), ("Cause", "#cause"), ("Fix", "#fix"),
              ("Safety", "#safety"), ("Evidence", "#evidence"),
              ("Trace", f"/{inc}/trace" if served else "trace.md"), ("JSON", f"/{inc}/json" if served else "approval_package.json")]
    o = [f"<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
         f"<title>{E(inc)} — Anet approval package</title><style>{CSS}</style></head><body>",
         _topbar(links), "<main>",
         f"<div id='summary'>{_verdict_badge(s)}{_sev_badge(s.get('severity'))}{_gate_badge(decision)}"
         f"<span class='meta'> {E(inc)} · package {E(pkg['package_id'])} · generated {E(pkg['generated_at'])} · status <b>{E(pkg['status'])}</b></span></div>",
         f"<h1>{E(s['headline'])}</h1>"]

    # where the reviewer stands
    if not decision:
        o.append("<div class='banner pend'><div class='grow'><b>Waiting for your decision.</b> Anet has stopped at the human "
                 "approval gate. It is read-only: it has changed nothing and cannot apply this recommendation.</div>"
                 "<a class='btn pri' href='#decision'>Go to decision ↓</a></div>")
    else:
        t, _ = GATE_TEXT.get(decision, (decision, ""))
        cls = "ok" if decision == "approve" else "no" if decision == "reject" else "warn"
        note = f" Note: “{E(str(gate.get('note')))}”" if gate.get("note") else ""
        o.append(f"<div class='banner {cls}'><div class='grow'><b>{E(t)}</b> by {E(str(gate.get('decided_by')))} at "
                 f"{E(str(gate.get('decided_at')))}.{note} Anet itself applies nothing: a person carries out the change "
                 "through the normal change process.</div></div>")
    if d.get("insufficient_evidence"):
        o.append(f"<div class='banner warn'><div class='grow'><b>Evidence is insufficient for a confident root cause.</b> "
                 f"{E(d.get('evidence_assessment', ''))}</div></div>")

    # at a glance
    fa = d["first_affected_component"]
    o.append("<div class='grid4'>"
             f"<div class='card'><h3>What broke</h3>{E(s['what_broke'])} {_ev_links(d['symptom'].get('evidence'))}</div>"
             f"<div class='card'><h3>Where it started</h3><code>{E(str(fa['component']))}</code><div class='muted'>first failure at {E(str(fa['onset']))}</div> {_ev_links(fa.get('evidence'))}</div>"
             f"<div class='card'><h3>Root cause</h3><b>{E(str(s['where']))}</b>"
             + (f" · change <code>{E(str(rc.get('change_id')))}</code>" if rc.get("change_id") else "")
             + f"<div class='muted'>{E(str(s['why']))}</div> {_ev_links(rc.get('evidence'))}</div>"
             f"<div class='card'><h3>What to change</h3><span class='label'>Proposed — not applied</span><div>{E(str(s['what_to_change']))}</div></div>"
             "</div>")

    # confidence + missing evidence
    f = c.get("factors") or {}
    rows = []
    if "hypothesis_support" in f:
        rows.append(("Support for the leading explanation", f.get("hypothesis_support")))
    if "margin_over_rival" in f:
        rows.append((f"Lead over the next best ({E(str(f.get('rival') or 'none'))})", f.get("margin_over_rival")))
    if "evidence_sufficiency" in f:
        rows.append(("Key data sources available", f.get("evidence_sufficiency")))
    fac = "".join(f"<div style='margin:8px 0 0'><div class='kv'>{k} <b>{float(v or 0):.2f}</b></div>{_meter(v, 'info')}</div>" for k, v in rows)
    if "cause_located" in f:
        fac += f"<div class='kv' style='margin-top:8px'>Cause pinned to a component: <b>{'yes' if f.get('cause_located') else 'no'}</b></div>"
    if f.get("independent_evidence_types"):
        fac += "<div class='kv'>Independent kinds of evidence: </div><div class='chips'>" + "".join(
            f"<span>{E(str(x))}</span>" for x in f["independent_evidence_types"]) + "</div>"
    o.append("<div class='grid2'>"
             f"<div class='card'><h3>How sure is Anet?</h3><div style='display:flex;gap:16px;align-items:center'>"
             f"<div class='big'>{c['score']:.2f}</div><div style='flex:1'><span class='badge {'b-grn' if lvl == 'high' else 'b-org' if lvl == 'medium' else 'b-red'}'>{E(lvl)} confidence</span>"
             f"{_meter(c['score'], lvl)}</div></div><p class='muted' style='margin:10px 0 0'>{E(LEVEL_HELP.get(lvl, ''))}</p>"
             f"{fac}<p class='meta'>{E(c.get('explanation', ''))}</p></div>"
             f"<div class='card'><h3>Severity</h3>{_sev_badge(s.get('severity'))} <span class='muted'>{E(_sev_why(det['severity']))}</span>"
             f"<h3 style='margin-top:16px'>Missing evidence</h3><p class='muted' style='margin:0 0 4px'>What Anet could not check. Each item could raise or lower confidence.</p>"
             f"<ul>{_li(d.get('missing_evidence'))}</ul>"
             f"<h3 style='margin-top:16px'>Initial signal</h3>{E(_signal_line(pkg))} "
             + (_ev_links([(pkg.get('input_signal') or {}).get('evidence')]) if (pkg.get('input_signal') or {}).get('evidence') else "")
             + "</div></div>")

    # decision
    o.append("<h2 id='decision'>Decision</h2><div class='card'>"
             "<p style='margin-top:0'>Anet is advisory. Only a named person can decide, and every decision is recorded "
             "in <code>decision.json</code>.</p><div class='choices'>"
             "<div class='choice'><b class='good'>Approve</b><br>You accept the diagnosis and authorise a person to make the "
             "change through the normal change process. Anet still applies nothing.</div>"
             "<div class='choice'><b class='bad'>Reject</b><br>The diagnosis or fix is wrong or not wanted. Say why in the note.</div>"
             "<div class='choice'><b>Request more investigation</b><br>Anet re-runs with your note as guidance and produces a new "
             "package, which stops here again.</div></div>")
    if decision:
        o.append(f"<p>{_gate_badge(decision)} by <b>{E(str(gate.get('decided_by')))}</b> at {E(str(gate.get('decided_at')))}</p>")
    elif interactive:
        o.append(f"""<form method='post' action='/decide/{E(inc)}' class='decide'>
<label class='meta'>Your name (required)</label><input type='text' name='by' required>
<label class='meta'>Note (for “request more investigation”, say what to look at)</label><textarea name='note' rows='2'></textarea>
<label class='chk'><input type='checkbox' id='ack'> <span>Before approving: I have read the evidence, the risks, the validation plan and the rollback.</span></label>
<button class='btn a' name='decision' value='approve'>Approve</button><button class='btn r' name='decision' value='reject'>Reject</button>
<button class='btn' name='decision' value='request_more_investigation'>Request more investigation</button></form>""")
    else:
        o.append(f"<p class='muted'>Decide in the review page (<code>python -m anet serve</code>) or with "
                 f"<code>python -m anet decide {E(inc)} approve|reject|more --by NAME --note TEXT</code>.</p>")
    o.append("</div>")

    # causal chain
    o.append("<h2 id='cause'>How it happened</h2><div class='card'><p class='muted' style='margin-top:0'>From the cause to the "
             "alert, step by step. Each step links to the evidence it rests on.</p><ol class='chain'>")
    for i, st in enumerate(d.get("causal_chain", []), 1):
        role = str(st.get("role") or "")
        cls = "rc" if role == "root_cause" else "sy" if role == "symptom" else ""
        q = f"<div class='muted'>“{E(st['quote'])}”</div>" if st.get("quote") else ""
        bad = " <span class='bad'>unsupported — removed</span>" if st.get("unsupported") else ""
        o.append(f"<li class='{cls}'><span class='dot'>{i}</span><b>{E(ROLE_NAMES.get(role, role.replace('_', ' ').capitalize()))}</b> · "
                 f"<code>{E(str(st.get('component')))}</code> <span class='muted'>{E(str(st.get('ts') or ''))}</span>"
                 f"<div>{E(str(st.get('claim')))} {_ev_links(st.get('evidence'))}</div>{q}{bad}</li>")
    o.append("</ol></div>")

    # recommendation
    imp = r.get("impact", {}) or {}
    tiers = imp.get("by_tier") or {}
    o.append(f"<h2 id='fix'>Recommended fix</h2><div class='card'><span class='label'>{E(str(r.get('status', '')))}</span>"
             f"<p><b>{E(str(r.get('kind')))}</b>: {E(str(r.get('summary')))} {_ev_links(r.get('evidence'))}</p>")
    tgt = r.get("target") or {}
    if tgt.get("component") or tgt.get("files"):
        o.append(f"<div class='kv'>Target: <b>{E(str(tgt.get('component') or ''))}</b>"
                 + (f" · files {E(', '.join(tgt.get('files') or []))}" if tgt.get("files") else "")
                 + (f" · repo {E(str(tgt.get('repo')))}" if tgt.get("repo") else "") + "</div>")
    o.append(f"<h3 style='margin-top:14px'>Steps</h3><ol>{_li(r.get('actions'))}</ol></div>")
    o.append("<div class='grid22'>"
             f"<div class='card'><h3>Risks</h3><ul>{_li(r.get('risks'))}</ul></div>"
             f"<div class='card'><h3>Impact and blast radius</h3><p style='margin:0'>{E(imp.get('description', ''))}</p>"
             + (("<div class='kv'>By criticality: " + " · ".join(f"{E(str(k))} <b>{E(str(v))}</b>" for k, v in tiers.items()) + "</div>") if tiers else "")
             + (("<div class='chips'>" + "".join(f"<span>{E(str(x))}</span>" for x in imp.get("components", [])) + "</div>") if imp.get("components") else "")
             + (f"<div class='kv'>Consumers: <b>{E(', '.join(imp.get('consumers', [])))}</b></div>" if imp.get("consumers") else "")
             + "</div>"
             f"<div class='card'><h3>Validation after the change</h3><ul>{_li(r.get('validation'))}</ul></div>"
             f"<div class='card'><h3>Rollback</h3><ul>{_li(r.get('rollback'))}</ul></div></div>")
    if r.get("proposed_patch"):
        p = r["proposed_patch"]
        o.append(f"<div class='card'><h3>Proposed patch</h3><span class='label'>{E(p['label'])}</span>"
                 f"<p class='muted'>{E(p['description'])} Green lines would be added, red lines removed.</p>{_diff(p['diff'])}</div>")
    if r.get("alternatives"):
        o.append("<div class='card'><h3>Alternatives</h3><ul>" + "".join(f"<li>{_alt(x)}</li>" for x in r["alternatives"]) + "</ul></div>")
    if r.get("llm_notes"):
        o.append(f"<div class='card'><h3>Investigator notes</h3><p>{E(r['llm_notes'])}</p></div>")

    # safety checks
    ro = g["read_only"]
    fp = ro.get("bundle_fingerprint")
    gr = g["grounding"]
    red = g.get("redactions") or {}
    n_red = sum(v for v in red.values() if isinstance(v, (int, float)))
    inj = g.get("prompt_injection_flags") or []
    o.append("<h2 id='safety'>Safety checks</h2><div class='tiles'>"
             f"<div class='tile'><div class='n {'good' if (not fp or fp['unchanged']) and not ro.get('write_attempts_blocked') else 'bad'}'>"
             f"{'Read-only' if not fp or fp['unchanged'] else 'CHANGED'}</div><div class='t'>"
             + (f"Incident data fingerprint identical before and after ({fp['files']} files)." if fp else "Only read tools are available.")
             + f" Write attempts blocked: {ro.get('write_attempts_blocked', 0)}.</div></div>"
             f"<div class='tile'><div class='n'>{n_red}</div><div class='t'>Secrets or personal values masked before storing or showing"
             + (f" ({E(', '.join(f'{k} {v}' for k, v in red.items()))})" if red else "") + "</div></div>"
             f"<div class='tile'><div class='n'>{len(inj)}</div><div class='t'>Instruction-like texts found in the data. Flagged and treated as data, never followed.</div></div>"
             f"<div class='tile'><div class='n'>{gr['claims_supported']}/{gr['claims_checked']}</div><div class='t'>Claims verified against retrieved evidence; {len(gr['unsupported_claims'])} unsupported.</div></div>"
             "</div>")
    o.append(f"<details><summary>Safety details: read-only proof, masking, injection attempts, grounding</summary>"
             f"<p>Read-only: {E(ro['enforcement'])}.</p>"
             + (f"<p>Bundle fingerprint (SHA-256 over {fp['files']} files): before <code>{E(fp['sha256_before'][:16])}…</code> "
                f"after <code>{E(fp['sha256_after'][:16])}…</code> — "
                f"<b>{'unchanged: read-only verified' if fp['unchanged'] else 'CHANGED'}</b></p>" if fp else "")
             + f"<p>Masked values: {E(json.dumps(red))}</p>"
             "<table><tr><th>Injection attempt (treated as data)</th><th>Rule</th><th>Evidence</th></tr>")
    for fl in inj:
        o.append(f"<tr><td>“{E(fl['snippet'])}”</td><td>{E(fl['rule'])}</td><td>{_ev_links([fl['evidence']])} {E(fl['source'])}</td></tr>")
    o.append("</table>")
    for u in gr["unsupported_claims"]:
        o.append(f"<div class='bad'>unsupported: {E(str(u))}</div>")
    o.append("</details>")

    # investigation detail
    o.append("<h2>Investigation detail</h2>")
    es = d.get("evidence_status")
    if es:
        cf = "".join(f"<li>{E(str(x['finding']))} {_ev_links(x.get('evidence'))}</li>" for x in es.get("confirmed_findings", [])) \
            or "<li class='muted'>none</li>"
        alt = "".join(f"<li>{E(str(x['hypothesis']))} <span class='muted'>({E(str(x['status']))}, {x['score']})</span></li>"
                      for x in es.get("open_alternatives", []))
        o.append("<details open><summary>What is confirmed, what is assumed, what was not available</summary>"
                 f"<b>Confirmed findings</b> (each backed by retrieved evidence)<ul>{cf}</ul>"
                 f"<b>Assumptions</b> (not verified by the agent)<ul>{_li(es.get('assumptions'))}</ul>"
                 + (f"<b>Alternatives not ruled out</b><ul>{alt}</ul>" if alt else "")
                 + f"<p><b>Sources read</b>: {E(', '.join(es.get('available_sources', [])) or 'none')}<br>"
                 f"<b>Sources not available</b>: {E(', '.join(es.get('unavailable_sources', [])) or 'none')}</p></details>")
    o.append("<details><summary>Real incident or false alarm? Detection and alert grouping</summary>"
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
    o.append("<details><summary>Explanations considered, best first</summary><table>"
             "<tr><th>Hypothesis</th><th>Status</th><th style='width:140px'>Score</th><th>Located at</th><th>For / against</th></tr>")
    for h in sorted(d.get("hypotheses", []), key=lambda h: -float(h.get("score") or 0)):
        fa_ = "".join(f"<div>+ {E(x['reason'][:220])} {_ev_links([x['evidence']] if x.get('evidence') else [])}</div>" for x in h.get("supporting", [])[:5])
        fa_ += "".join(f"<div class='bad'>− {E(x['reason'][:220])} {_ev_links([x['evidence']] if x.get('evidence') else [])}</div>" for x in h.get("refuting", [])[:4])
        o.append(f"<tr><td><b>{E(h['id'])}</b><div class='muted'>{E(h['statement'])}</div></td><td>{E(h['status'])}</td>"
                 f"<td>{h['score']:.2f}{_meter(h['score'], 'info')}</td><td>{E(str(h.get('cause_component') or '—'))} {E(str(h.get('change_id') or ''))}</td><td>{fa_}</td></tr>")
    o.append("</table></details>")
    o.append("<details><summary>Timeline</summary><table>")
    for t in d.get("timeline", []):
        o.append(f"<tr><td><code>{E(str(t['ts']))}</code></td><td>{E(t['kind'])}{' <b class=bad>suspect</b>' if t.get('suspect') else ''}</td><td>{E(t['text'])}</td><td>{_ev_links(t.get('evidence'))}</td></tr>")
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
    u = pkg["usage"]
    ag = pkg.get("agent") or {}
    by_tool = u.get("tool_calls_by_name") or {}
    o.append("<details><summary>How this package was produced: mode, lookups, AI calls, tokens, configuration</summary>"
             f"<div class='tiles'><div class='tile'><div class='n'>{E(str(ag.get('mode') or 'offline'))}</div><div class='t'>mode"
             + (f" · {E(str(ag.get('provider')))} {E(str(ag.get('model') or ''))}" if ag.get("provider") and u.get("llm_calls") else "")
             + f"</div></div><div class='tile'><div class='n'>{u['tool_calls']}</div><div class='t'>read-only lookups (logs, runs, changes, lineage…)</div></div>"
             f"<div class='tile'><div class='n'>{u['llm_calls']}</div><div class='t'>AI model calls</div></div>"
             f"<div class='tile'><div class='n'>{u['input_tokens']}/{u['output_tokens']}</div><div class='t'>tokens in / out</div></div>"
             f"<div class='tile'><div class='n'>{u.get('wall_clock_seconds')} s</div><div class='t'>investigation time</div></div></div>"
             f"<p class='muted'>{AI_HELP}</p>"
             + (("<p><b>Lookups by tool</b>: " + E(", ".join(f"{k} {v}" for k, v in by_tool.items())) + "</p>") if by_tool else "")
             + f"<p>Compute: {E(_compute(u))}</p>"
             f"<pre>{E(json.dumps(pkg['agent'], indent=1))}</pre></details>")

    # evidence
    o.append(f"<h2 id='evidence'>Evidence ({len(pkg['evidence'])} items)</h2>"
             "<p class='muted'>Everything Anet retrieved, already masked. Click an <span class='mono'>E-###</span> link anywhere on "
             "this page to jump here.</p><div class='toolbar'><label class='chk' style='margin:0'><input type='checkbox' id='evc'> "
             "<span>Only evidence cited in the diagnosis</span></label><input type='search' id='evq' placeholder='Search evidence…'></div>")
    for e in pkg["evidence"]:
        flag = " · <span class='badge b-org'>injection flagged</span>" if e.get("injection_flags") else ""
        cited = " · <span class='badge b-blu'>cited</span>" if e.get("cited") else ""
        o.append(f"<details class='evi' data-cited='{1 if e.get('cited') else 0}' id='{E(e['id'])}'><summary>{E(e['id'])} · {E(e['tool'])} · {E(e['title'])}"
                 f"{cited}{flag}</summary>"
                 f"<div class='muted'>args {E(json.dumps(e['args']))} · source {E(e['source'])} · sha256 {E(e['sha256'][:16])}</div>"
                 f"<pre>{E(e.get('content', ''))}</pre></details>")
    o.append("<script>"
             "function op(h){const d=document.querySelector(h);if(d&&d.tagName==='DETAILS'){d.open=true;d.style.display=''}}"
             "if(location.hash)op(location.hash);"
             "document.querySelectorAll('a.ev').forEach(a=>a.addEventListener('click',()=>op(a.getAttribute('href'))));"
             "const q=document.getElementById('evq'),c=document.getElementById('evc');"
             "function evf(){const t=(q.value||'').toLowerCase();document.querySelectorAll('details.evi').forEach(d=>{"
             "const ok=(!c.checked||d.dataset.cited==='1')&&(!t||d.textContent.toLowerCase().includes(t));d.style.display=ok?'':'none'})}"
             "if(q){q.addEventListener('input',evf);c.addEventListener('change',evf)}"
             "document.querySelectorAll('form.decide').forEach(f=>f.addEventListener('submit',e=>{const b=e.submitter;"
             "if(b&&b.value==='approve'&&!f.querySelector('#ack').checked){e.preventDefault();"
             "alert('Tick the box to confirm you have read the evidence, risks, validation and rollback before approving.')}}));"
             "</script>")
    o.append("</main></body></html>")
    return "".join(o)


def render_index(rows: list[dict], meta: dict | None = None) -> str:
    meta = meta or {}
    tot = meta.get("totals") or {}
    n = len(rows)
    pending = sum(1 for r in rows if r["gate"] == "pending")
    fa = sum(1 for r in rows if r.get("verdict") == "false_alarm" and not r.get("insufficient"))
    inc_ = sum(1 for r in rows if r.get("insufficient"))
    real = n - fa - inc_
    sev1 = sum(1 for r in rows if str(r.get("severity", "")).startswith("SEV1") and r.get("verdict") != "false_alarm")
    llm = tot.get("llm_calls", sum(r.get("llm_calls", 0) for r in rows))
    models = meta.get("models") or {}
    mode = ("<span class='dim'>Offline mode · no AI model used</span>" if not llm else
            "<span class='dim'>AI model: " + E(", ".join(models) or "connected") + "</span>")
    o = [f"<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
         f"<title>Anet — incident review queue</title><style>{CSS}</style></head><body>",
         _topbar([("Incident review queue", "#")], mode), "<main>",
         "<h1>Incident review queue</h1>",
         f"<p class='muted' style='margin-top:0'>Anet investigated {n} incident{'s' if n != 1 else ''}. Each one stopped at the human "
         "approval gate: nothing has been changed anywhere. Open an incident to see what broke, why, the evidence, and the "
         "proposed fix, then approve, reject or ask for more investigation.</p>",
         "<div class='tiles'>"
         f"<div class='tile'><div class='n' style='color:var(--blu)'>{pending}</div><div class='t'>waiting for a decision</div></div>"
         f"<div class='tile'><div class='n' style='color:var(--red)'>{real}</div><div class='t'>real incidents ({sev1} SEV1)</div></div>"
         f"<div class='tile'><div class='n'>{fa}</div><div class='t'>false alarms</div></div>"
         f"<div class='tile'><div class='n' style='color:var(--yel)'>{inc_}</div><div class='t'>inconclusive: evidence too weak</div></div>"
         f"<div class='tile'><div class='n'>{n - pending}</div><div class='t'>decided</div></div></div>",
         "<div class='toolbar'>"
         + "".join(f"<button class='chipbtn{' on' if k == 'all' else ''}' data-f='{k}'>{t}</button>" for k, t in
                   [("all", "All"), ("pending", "Waiting"), ("decided", "Decided"), ("incident", "Incidents"),
                    ("false_alarm", "False alarms"), ("inconclusive", "Inconclusive"), ("high", "High confidence")])
         + "<input type='search' id='q' placeholder='Search ID, component, change…'></div>"]
    if not rows:
        o.append("<div class='card empty'>No packages yet. Run <code>python -m anet run-all</code>.</div>")
    for r in rows:
        kind = "inconclusive" if r.get("insufficient") else ("false_alarm" if r.get("verdict") == "false_alarm" else "incident")
        tags = " ".join([kind, "pending" if r["gate"] == "pending" else "decided", str(r.get("level", ""))])
        s = {"insufficient_evidence": r.get("insufficient"), "verdict": r.get("verdict")}
        sev = str(r.get("severity") or "")
        where = r.get("where")
        change = r.get("change_id")
        text = " ".join(str(x) for x in [r["incident_id"], r["headline"], where, change, r.get("what_broke")]).lower()
        o.append(f"<a class='inc' href='{E(r['href'])}' data-tags='{E(tags)}' data-text='{E(text)}'>"
                 f"<span class='stripe s-{E(sev[:4])}'></span><div class='body'>"
                 f"<div><b>{E(r['incident_id'])}</b> &nbsp;{_verdict_badge(s)}{_sev_badge(sev)}{_gate_badge(r['gate'])}</div>"
                 f"<div class='hl'>{E(r['headline'])}</div>"
                 + (f"<div class='kv'>What broke: {E(str(r.get('what_broke'))[:180])}</div>" if r.get("what_broke") else "")
                 + (f"<div class='kv'>Root cause: <b>{E(str(where))}</b>" + (f" · change <code>{E(str(change))}</code>" if change else "") + "</div>"
                    if where and kind == "incident" else "")
                 + "</div><div class='side'>"
                 f"<div class='kv'>Confidence <b>{r['confidence']:.2f}</b> · {E(str(r['level']))}</div>{_meter(r['confidence'], r['level'])}"
                 f"<div class='kv'>{r['tool_calls']} read-only lookups · {E(str(r.get('seconds', '')))} s</div>"
                 "<span class='btn pri' style='text-align:center;margin:4px 0 0'>Review →</span></div></a>")
    o.append("<div id='none' class='card empty' style='display:none'>No incidents match this filter.</div>")
    o.append("<details style='margin-top:24px'><summary>How to read this page</summary><ul>"
             "<li><b>Incident / False alarm / Inconclusive</b>: whether Anet thinks something really broke, the alert fired on "
             "normal behaviour (a weekly or holiday pattern, an over-tight monitor), or the evidence is too weak to say.</li>"
             "<li><b>SEV1–SEV4</b>: severity, from the criticality of the affected data, how far the damage spread, and whether an SLA was breached. SEV1 is the most urgent.</li>"
             "<li><b>Confidence</b>: how strongly the retrieved evidence supports the diagnosis, from 0 to 1. High is 0.75 or more, medium 0.5 or more.</li>"
             "<li><b>Read-only lookups</b>: how many times Anet read logs, run history, metrics, changes, lineage or code. It has no tool that can write.</li>"
             f"<li>{AI_HELP}</li></ul></details>")
    o.append(f"<p class='meta' style='margin-top:18px'>Totals: {tot.get('tool_calls', sum(r['tool_calls'] for r in rows))} read-only lookups · "
             f"{llm} AI model calls · {tot.get('input_tokens', 0)}/{tot.get('output_tokens', 0)} tokens in/out · "
             f"{round(float(tot.get('wall_clock_seconds', 0) or 0), 2)} s in total. Full record: <a href='usage_declaration.json'>usage_declaration.json</a>.</p>")
    o.append("<script>let F='all';const Q=document.getElementById('q');"
             "function ap(){const t=(Q.value||'').toLowerCase();let k=0;document.querySelectorAll('a.inc').forEach(a=>{"
             "const ok=(F==='all'||a.dataset.tags.split(' ').includes(F))&&(!t||a.dataset.text.includes(t));a.style.display=ok?'':'none';if(ok)k++});"
             "document.getElementById('none').style.display=k?'none':''}"
             "document.querySelectorAll('.chipbtn').forEach(b=>b.addEventListener('click',()=>{F=b.dataset.f;"
             "document.querySelectorAll('.chipbtn').forEach(x=>x.classList.toggle('on',x===b));ap()}));Q.addEventListener('input',ap);</script>")
    o.append("</main></body></html>")
    return "".join(o)
