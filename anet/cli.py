"""Command line interface.

  python -m anet run --bundle incidents/INC-2001        investigate one bundle
  python -m anet run --bundle DIR --signal-text "..."   start from a free-text report instead of signal.json
  python -m anet run-all [--incidents incidents]        investigate every bundle
  python -m anet eval                                   score against incidents/_answers (practice only)
  python -m anet decide INC-2001 approve --by NAME      record a human decision
  python -m anet serve                                  local review UI (approve / reject / send back)
  python -m anet validate-bundle incidents/INC-2001     check a bundle against docs/BUNDLE_FORMAT.md
  python -m anet selftest-llm                           test the Claude code path against a local mock API
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

from anet import __version__
from anet.config import AgentConfig
from anet.playbooks import PlaybookRegistry

ROOT = Path.cwd()


def _registry(args) -> PlaybookRegistry:
    return PlaybookRegistry.load(extra_dirs=[Path(p) for p in (getattr(args, "playbooks", None) or [])])


def _config(args) -> AgentConfig:
    ov = {}
    if getattr(args, "mode", None):
        ov["mode"] = args.mode
    for k in ("provider", "base_url", "api_key_env"):
        if getattr(args, k, None):
            ov[k] = getattr(args, k)
    if getattr(args, "provider", None) and not getattr(args, "mode", None):
        ov["mode"] = "auto"  # naming a provider means "use it if it works"
    if getattr(args, "model", None):
        ov["model"] = args.model
    if getattr(args, "effort", None):
        ov["effort"] = args.effort
    return AgentConfig.load(Path(args.config) if getattr(args, "config", None) else None, **ov)


def make_llm(config: AgentConfig, quiet: bool = False):
    if config.mode == "offline":
        return None
    from anet.reasoning import providers

    def unavailable(reason: str):
        if config.mode == "llm":
            raise SystemExit(f"error: --mode llm requested but agent '{config.provider}' is unavailable ({reason}). "
                             "Use --mode auto or --mode offline to run the deterministic investigator.")
        msg = f"agent '{config.provider}' unavailable ({reason}); running the deterministic investigator only."
        if not quiet:
            print("note: " + msg, file=sys.stderr)
        return None

    try:
        llm = providers.create(config)
    except providers.ProviderError as exc:
        return unavailable(str(exc))
    try:
        problem = llm.preflight()
    except Exception as exc:  # a plugin's preflight must not crash the run
        problem = f"{type(exc).__name__}: {str(exc)[:160]}"
    if problem:
        return unavailable(f"start-up check failed: {problem}")
    if not quiet:
        print(f"note: agent enabled: {getattr(llm, 'provider', config.provider)} / {getattr(llm, 'model', config.model)} "
              f"-> {getattr(llm, 'endpoint', '?')}", file=sys.stderr)
    return llm


def investigate(bundle: Path, out_root: Path, config: AgentConfig, registry: PlaybookRegistry, llm=None,
                reviewer_note: str | None = None, quiet: bool = False, signal_text: str | None = None) -> dict:
    from anet.pipeline import Investigation, RunOptions
    inv = Investigation(bundle, config, registry, llm=llm,
                        options=RunOptions(reviewer_note=reviewer_note, signal_text=signal_text))
    pkg = inv.run()
    return write_outputs(inv, pkg, out_root, reviewer_note, quiet)


def write_outputs(inv, pkg: dict, out_root: Path, reviewer_note: str | None = None, quiet: bool = False,
                  stream=None) -> dict:
    from anet.render import render_html, render_markdown
    stream = stream or sys.stdout
    out = out_root / pkg["incident_id"]
    out.mkdir(parents=True, exist_ok=True)
    if reviewer_note:
        # keep the superseded package for audit
        old = out / "approval_package.json"
        if old.exists():
            stamp = time.strftime("%Y%m%dT%H%M%S")
            old.rename(out / f"approval_package.superseded-{stamp}.json")
        for f in ("decision.json",):
            if (out / f).exists():
                (out / f).rename(out / f"{f}.superseded-{time.strftime('%Y%m%dT%H%M%S')}")
    (out / "approval_package.json").write_text(json.dumps(pkg, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    (out / "approval_package.md").write_text(render_markdown(pkg), encoding="utf-8")
    (out / "approval_package.html").write_text(render_html(pkg), encoding="utf-8")
    inv.trace.write_jsonl(out / "trace.jsonl")
    (out / "trace.md").write_text(inv.trace.to_markdown(), encoding="utf-8")
    (out / "usage.json").write_text(json.dumps({"incident_id": pkg["incident_id"], **pkg["usage"],
                                                "model": pkg["agent"]["model"], "mode": pkg["agent"]["mode"],
                                                "provider": pkg["agent"].get("provider"),
                                                "endpoint": pkg["agent"].get("endpoint")}, indent=2),
                                    encoding="utf-8")
    if not quiet:
        s = pkg["summary"]
        print(f"{pkg['incident_id']}: {s['headline']}", file=stream)
        print(f"   root cause: {s['where']} | change {pkg['diagnosis']['root_cause'].get('change_id')} | "
              f"confidence {s['confidence']:.2f} ({s['confidence_level']}) | tools {pkg['usage']['tool_calls']} | "
              f"LLM calls {pkg['usage']['llm_calls']} | {pkg['usage'].get('wall_clock_seconds')}s", file=stream)
        print(f"   -> {out / 'approval_package.html'}  (status {pkg['status']})", file=stream)
    return pkg


def stored_signal_text(pkg: dict, bundle: Path) -> str | None:
    """For a re-investigation: a package started from --signal-text keeps its (masked) report text,
    because the bundle itself may have no signal to start from again."""
    from anet.bundle import has_signal
    sig = pkg.get("input_signal") or {}
    if sig.get("source") == "--signal-text" and sig.get("report_text"):
        return sig["report_text"]
    return None if has_signal(bundle) else (sig.get("report_text") or None)


def _signal_text_arg(args) -> str | None:
    t = getattr(args, "signal_text", None)
    if t and t.startswith("@"):
        return Path(t[1:]).read_text(encoding="utf-8-sig")
    return t


def write_index(out_root: Path) -> None:
    from anet.render import render_index
    rows, totals = [], {"incidents": 0, "tool_calls": 0, "llm_calls": 0, "input_tokens": 0, "output_tokens": 0,
                        "cache_read_input_tokens": 0, "blocked_write_attempts": 0, "wall_clock_seconds": 0.0}
    models: dict[str, int] = {}
    endpoints: set[str] = set()
    for p in sorted(out_root.glob("*/approval_package.json")):
        try:
            pkg = json.loads(p.read_text(encoding="utf-8"))
            u = pkg["usage"]
            pkg["summary"]["headline"], pkg["approval_gate"]
        except (OSError, ValueError, KeyError, TypeError) as exc:
            print(f"note: skipping unreadable package {p} ({type(exc).__name__})", file=sys.stderr)
            continue
        rows.append({"incident_id": pkg["incident_id"], "href": f"{pkg['incident_id']}/approval_package.html",
                     "headline": pkg["summary"]["headline"], "severity": pkg["summary"]["severity"],
                     "confidence": pkg["summary"]["confidence"], "level": pkg["summary"]["confidence_level"],
                     "gate": pkg["approval_gate"].get("decision") or "pending", "tool_calls": u["tool_calls"],
                     "llm_calls": u["llm_calls"], "verdict": pkg["summary"].get("verdict"),
                     "insufficient": bool(pkg["summary"].get("insufficient_evidence")),
                     "where": pkg["summary"].get("where"),
                     "change_id": ((pkg.get("diagnosis") or {}).get("root_cause") or {}).get("change_id"),
                     "what_broke": pkg["summary"].get("what_broke"), "seconds": u.get("wall_clock_seconds")})
        totals["incidents"] += 1
        for k in totals:
            if k != "incidents" and isinstance(u.get(k), (int, float)):
                totals[k] += u[k]
        comp = u.get("compute") or {}
        totals["cpu_seconds"] = round(totals.get("cpu_seconds", 0.0) + float(comp.get("cpu_seconds") or 0), 2)
        if comp.get("process_peak_memory_mb") is not None:
            totals["peak_memory_mb"] = max(totals.get("peak_memory_mb", 0.0), comp["process_peak_memory_mb"])
        for m, n in (u.get("llm_models") or {}).items():
            models[m] = models.get(m, 0) + n
        ag = pkg.get("agent") or {}
        if ag.get("provider") and (u.get("llm_calls") or ag.get("provider") == "mcp"):
            endpoints.add(f"{ag.get('provider') or 'llm'} -> {ag.get('endpoint') or 'unspecified'}")
    totals["wall_clock_seconds"] = round(totals["wall_clock_seconds"], 2)
    (out_root / "index.html").write_text(render_index(rows, {"totals": totals, "models": models}), encoding="utf-8")
    decl = {"generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "agent_version": __version__,
            "models_used": models or {"none (offline deterministic mode)": 0}, "totals": totals,
            "external_services": ([f"{e} (receives only redacted evidence)" for e in sorted(endpoints)]
                                  if endpoints else ["none"]),
            "per_incident": rows}
    (out_root / "usage_declaration.json").write_text(json.dumps(decl, indent=2), encoding="utf-8")


def cmd_run(args) -> int:
    cfg, reg = _config(args), _registry(args)
    from anet.bundle import has_signal
    bundle = Path(args.bundle)
    try:
        text = _signal_text_arg(args)
    except OSError as exc:
        print(f"error: cannot read the report file: {exc}", file=sys.stderr)
        return 1
    if not bundle.is_dir() or not (text or has_signal(bundle)):
        print(f"error: {bundle} is not an incident bundle (no signal.json or signal.txt) and no --signal-text "
              "was given. See docs/BUNDLE_FORMAT.md", file=sys.stderr)
        return 1
    llm = make_llm(cfg)
    try:
        investigate(bundle, Path(args.out), cfg, reg, llm, reviewer_note=args.note, signal_text=text)
    except Exception as exc:
        print(f"{bundle.name}: FAILED {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    write_index(Path(args.out))
    return 0


def _bundles(root: Path) -> list[Path]:
    from anet.bundle import has_signal
    return sorted(p for p in root.iterdir() if p.is_dir() and not p.name.startswith("_") and has_signal(p))


def cmd_run_all(args) -> int:
    cfg, reg = _config(args), _registry(args)
    llm = make_llm(cfg)
    root = Path(args.incidents)
    if not root.is_dir():
        print(f"error: incidents directory {root} not found", file=sys.stderr)
        return 1
    bundles = _bundles(root)
    if not bundles:
        print(f"no bundles found in {args.incidents}", file=sys.stderr)
        return 1
    failed = []
    for b in bundles:
        try:
            investigate(b, Path(args.out), cfg, reg, llm)
        except Exception as exc:  # one bad bundle must not stop the batch
            failed.append(b.name)
            print(f"{b.name}: FAILED {type(exc).__name__}: {exc}", file=sys.stderr)
    write_index(Path(args.out))
    print(f"\nindex: {Path(args.out) / 'index.html'}   usage declaration: {Path(args.out) / 'usage_declaration.json'}")
    if failed:
        print(f"{len(failed)} bundle(s) failed: {', '.join(failed)}", file=sys.stderr)
    interactive = sys.stdin.isatty() and sys.stdout.isatty() and not os.environ.get("CI")
    if getattr(args, "no_browser", False) or not interactive:
        print("Review and decide in the browser with:  python -m anet serve")
        return 0
    print("\nStarting the review page. Keep this window open while you review; press Ctrl+C to stop.", flush=True)
    from anet.server import serve
    serve(Path(args.out), root, args, host=args.host, port=args.port)
    return 0


def cmd_eval(args) -> int:
    from anet.evaluate import evaluate
    cfg, reg = _config(args), _registry(args)
    llm = make_llm(cfg)
    report = evaluate(Path(args.incidents), Path(args.out), cfg, reg, llm)
    print(json.dumps(report["aggregate"], indent=2))
    return 0


def cmd_stress(args) -> int:
    from anet.devtools.stress import render_table, run_stress
    cfg, reg = _config(args), _registry(args)
    only = [x.strip() for x in args.only.split(",")] if args.only else None
    report = run_stress(Path(args.incidents), cfg, reg, make_llm(cfg), only=only, seed=args.seed, out_root=Path(args.out))
    print(render_table(report))
    print(f"written: {Path(args.out) / 'stress_report.json'}, {Path(args.out) / 'stress_report.md'}")
    return 0


def cmd_decide(args) -> int:
    from anet.gate import record_decision
    out = Path(args.out) / args.incident
    if not (out / "approval_package.json").exists():
        print(f"no package at {out}", file=sys.stderr)
        return 1
    rec = record_decision(out, args.decision, args.by, args.note or "")
    print(json.dumps(rec, indent=2))
    if rec["decision"] == "request_more_investigation":
        pkg = json.loads((out / "approval_package.json").read_text(encoding="utf-8"))
        bundle = Path(args.incidents) / pkg["incident_id"]
        if not bundle.exists():
            print(f"bundle {bundle} not found; re-run manually with: python -m anet run --bundle <path> --note \"...\"")
            return 0
        cfg, reg = _config(args), _registry(args)
        print("re-investigating with the reviewer's note as guidance ...")
        investigate(bundle, Path(args.out), cfg, reg, make_llm(cfg), reviewer_note=args.note or "Reviewer requested more investigation",
                    signal_text=stored_signal_text(pkg, bundle))
        write_index(Path(args.out))
    else:
        from anet.render import render_html, render_markdown
        pkg = json.loads((out / "approval_package.json").read_text(encoding="utf-8"))
        (out / "approval_package.html").write_text(render_html(pkg), encoding="utf-8")
        (out / "approval_package.md").write_text(render_markdown(pkg), encoding="utf-8")
        write_index(Path(args.out))
    return 0


def cmd_serve(args) -> int:
    from anet.server import serve
    serve(Path(args.out), Path(args.incidents), args, host=args.host, port=args.port)
    return 0


def cmd_mcp(args) -> int:
    """Serve one incident to an external agent over MCP (stdio). stdout carries the protocol only."""
    from anet.mcp_server import McpBridge
    from anet.pipeline import Investigation, RunOptions
    from anet.bundle import has_signal
    bundle = Path(args.bundle)
    text = _signal_text_arg(args)
    if not bundle.is_dir() or not (text or has_signal(bundle)):
        print(f"error: {bundle} is not an incident bundle (no signal.json or signal.txt) and no --signal-text", file=sys.stderr)
        return 1
    cfg = AgentConfig.load(Path(args.config) if args.config else None)
    bridge = McpBridge(cfg)
    inv = Investigation(bundle, cfg, _registry(args), llm=bridge,
                        options=RunOptions(reviewer_note=args.note, signal_text=text))
    print(f"anet MCP server: investigating {bundle.name}; waiting for an agent on stdio", file=sys.stderr)
    pkg = inv.run()
    write_outputs(inv, pkg, Path(args.out), args.note, quiet=False, stream=sys.stderr)
    write_index(Path(args.out))
    s = pkg["summary"]
    bridge.serve_after({"incident_id": pkg["incident_id"], "status": pkg["status"], "headline": s["headline"],
                        "confidence": s["confidence"], "confidence_level": s["confidence_level"],
                        "agent_result_used": pkg["agent"]["mode"] == "llm",
                        "package": str((Path(args.out) / pkg["incident_id"] / "approval_package.html").resolve()),
                        "next_step": "a human reviews and decides: python -m anet decide <id> approve|reject|more --by NAME"})
    return 0


def cmd_selftest_llm(args) -> int:
    from anet.devtools.selftest import run_all
    provider = args.provider
    try:
        import anthropic  # noqa: F401
    except ImportError:
        if provider == "anthropic":
            print("the anthropic SDK is not installed: pip install -r requirements.txt", file=sys.stderr)
            return 1
        if provider == "all":
            print("note: anthropic SDK not installed; testing the OpenAI-compatible adapter only\n")
            provider = "openai-compatible"
    bundle = Path(args.bundle) if args.bundle else next(iter(_bundles(Path(args.incidents))), None)
    if bundle is None:
        print("no bundle found", file=sys.stderr)
        return 1
    print(f"Agent self-test on {bundle.name}: the real agent adapters against LOCAL MOCK APIs (no key, no network,")
    print("no cost). The mocks check every request against each API's rules (Anthropic Messages; OpenAI-compatible")
    print("Chat Completions, which OpenAI, Gemini, Ollama, vLLM and LM Studio speak) and inject failure modes.")
    print("This verifies plumbing and safe degradation, not diagnostic quality.\n")
    results = run_all(bundle, provider)
    last = None
    for r in results:
        if r.get("provider") != last:
            last = r.get("provider")
            print(f"[{last}]")
        print(f"{'PASS' if r['ok'] else 'FAIL'}  {r['scenario']:<24} {r['description']}")
        print(f"      -> {r['outcome']}")
        for k, v in r["checks"].items():
            if not v:
                print(f"      x {k}")
        for v in r["violations"][:5]:
            print(f"      API contract violation: {v}")
    bad = sum(not r["ok"] for r in results)
    print(f"\n{len(results) - bad}/{len(results)} scenarios passed")
    return 1 if bad else 0


def cmd_validate(args) -> int:
    from anet.bundle import Bundle, BundleError
    try:
        b = Bundle.open(Path(args.bundle))
        sig = b.signal
    except BundleError as exc:
        print(f"INVALID: {exc}")
        return 1
    print(f"bundle {b.bundle_id}: sources available = {b.available_sources()}")
    missing = [k for k in ("component", "fired_at") if not sig.get(k)]
    if b.signal_origin == "free_text":
        print(f"  free-text report: {sig.get('derived_from_text')}")
        for k in missing:  # a report that names no component can still be investigated, with less context
            print(f"  WARNING could not extract '{k}' from the report")
        missing = []
    for k in missing:
        print(f"  ERROR signal.json missing '{k}'")
    for n in b.notes:
        print(f"  note: {n}")
    print("OK" if not missing else "INVALID")
    return 0 if not missing else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="anet", description="Read-only incident investigation agent with a human approval gate.")
    ap.add_argument("--version", action="version", version=f"anet {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p, bundle=False):
        p.add_argument("--out", default="out", help="output directory (default: out)")
        p.add_argument("--incidents", default="incidents", help="directory of incident bundles")
        p.add_argument("--config", help="path to anet.toml (default: ./anet.toml if present)")
        p.add_argument("--mode", choices=["offline", "auto", "llm"],
                       help="offline (default): deterministic agent, no network; auto: add the Claude investigator "
                            "when credentials work; llm: require the Claude investigator")
        p.add_argument("--provider", help="agent to add: anthropic (default), openai, gemini, ollama, lmstudio, vllm, "
                                          "groq, openrouter, mistral, openai-compatible, or package.module:Class. "
                                          "Implies --mode auto unless --mode is given")
        p.add_argument("--base-url", dest="base_url", help="URL of an OpenAI-compatible server (overrides the preset)")
        p.add_argument("--api-key-env", dest="api_key_env", help="NAME of the env var that holds the API key")
        p.add_argument("--model", help="model id for the chosen provider (default claude-opus-5-5)")
        p.add_argument("--effort", choices=["low", "medium", "high", "xhigh", "max"])
        p.add_argument("--playbooks", action="append", help="extra playbook directory (repeatable)")

    p = sub.add_parser("run", help="investigate one incident bundle")
    p.add_argument("--bundle", required=True)
    p.add_argument("--note", help="reviewer guidance for a re-investigation")
    p.add_argument("--signal-text", dest="signal_text",
                   help="start from a free-text incident report instead of signal.json (or @file.txt)")
    common(p)
    p.set_defaults(fn=cmd_run)
    p = sub.add_parser("run-all", help="investigate every bundle in --incidents, then open the review page")
    p.add_argument("--no-browser", action="store_true",
                   help="only write the packages; do not start the review page (automatic when not in a terminal)")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8765)
    common(p)
    p.set_defaults(fn=cmd_run_all)
    p = sub.add_parser("eval", help="score packages against incidents/_answers (practice set only)")
    common(p)
    p.set_defaults(fn=cmd_eval)
    p = sub.add_parser("stress", help="perturbation benchmark: modify bundles the way judges might and re-score")
    common(p)
    p.add_argument("--only", help="comma-separated perturbation names (default: all)")
    p.add_argument("--seed", type=int, default=7)
    p.set_defaults(fn=cmd_stress)
    p = sub.add_parser("decide", help="record a human decision at the approval gate")
    p.add_argument("incident")
    p.add_argument("decision", choices=["approve", "reject", "more"])
    p.add_argument("--by", required=True, help="reviewer name")
    p.add_argument("--note", default="")
    common(p)
    p.set_defaults(fn=cmd_decide)
    p = sub.add_parser("serve", help="local web UI for reviewing packages and deciding")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--no-browser", action="store_true", help="do not open the browser automatically")
    common(p)
    p.set_defaults(fn=cmd_serve)
    p = sub.add_parser("mcp", help="let an external agent investigate one bundle over MCP (stdio)")
    p.add_argument("--bundle", required=True)
    p.add_argument("--out", default="out")
    p.add_argument("--note", help="reviewer guidance passed to the agent in the brief")
    p.add_argument("--signal-text", dest="signal_text", help="free-text incident report instead of signal.json (or @file.txt)")
    p.add_argument("--config", help="path to anet.toml")
    p.add_argument("--playbooks", action="append", help="extra playbook directory (repeatable)")
    p.set_defaults(fn=cmd_mcp)
    p = sub.add_parser("selftest-llm", help="test the agent code paths against local mock APIs (no key needed)")
    p.add_argument("--bundle", help="bundle to use (default: the first one in --incidents)")
    p.add_argument("--incidents", default="incidents")
    p.add_argument("--provider", choices=["all", "anthropic", "openai-compatible"], default="all")
    p.set_defaults(fn=cmd_selftest_llm)
    p = sub.add_parser("validate-bundle", help="check an incident bundle")
    p.add_argument("bundle")
    p.set_defaults(fn=cmd_validate)
    args = ap.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
