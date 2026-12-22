"""Command line interface.

  python -m sentinel run --bundle incidents/INC-2001        investigate one bundle
  python -m sentinel run-all [--incidents incidents]        investigate every bundle
  python -m sentinel eval                                   score against incidents/_answers (practice only)
  python -m sentinel decide INC-2001 approve --by NAME      record a human decision
  python -m sentinel serve                                  local review UI (approve / reject / send back)
  python -m sentinel validate-bundle incidents/INC-2001     check a bundle against docs/BUNDLE_FORMAT.md
  python -m sentinel selftest-llm                           test the Claude code path against a local mock API
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from sentinel import __version__
from sentinel.config import AgentConfig
from sentinel.playbooks import PlaybookRegistry

ROOT = Path.cwd()


def _registry(args) -> PlaybookRegistry:
    return PlaybookRegistry.load(extra_dirs=[Path(p) for p in (getattr(args, "playbooks", None) or [])])


def _config(args) -> AgentConfig:
    ov = {}
    if getattr(args, "mode", None):
        ov["mode"] = args.mode
    if getattr(args, "model", None):
        ov["model"] = args.model
    if getattr(args, "effort", None):
        ov["effort"] = args.effort
    return AgentConfig.load(Path(args.config) if getattr(args, "config", None) else None, **ov)


def make_llm(config: AgentConfig, quiet: bool = False):
    if config.mode == "offline":
        return None
    from sentinel.reasoning.llm import ClaudeInvestigator, llm_available

    def unavailable(reason: str):
        if config.mode == "llm":
            raise SystemExit(f"error: --mode llm requested but the LLM is unavailable ({reason}). "
                             "Use --mode auto or --mode offline to run the deterministic investigator.")
        msg = f"LLM mode unavailable ({reason}); running the deterministic investigator only."
        if not quiet:
            print("note: " + msg, file=sys.stderr)
        return None

    if not llm_available():
        return unavailable("install `anthropic` and run `ant auth login` or set ANTHROPIC_API_KEY")
    try:
        llm = ClaudeInvestigator(config)
    except Exception as exc:  # e.g. no resolvable credentials
        return unavailable(f"{type(exc).__name__}: {str(exc)[:160]}")
    problem = llm.preflight()
    if problem:
        return unavailable(f"credential/model check failed: {problem}")
    if not quiet:
        print(f"note: LLM investigator enabled ({config.model}, effort {config.effort})", file=sys.stderr)
    return llm


def investigate(bundle: Path, out_root: Path, config: AgentConfig, registry: PlaybookRegistry, llm=None,
                reviewer_note: str | None = None, quiet: bool = False) -> dict:
    from sentinel.pipeline import Investigation, RunOptions
    from sentinel.render import render_html, render_markdown
    inv = Investigation(bundle, config, registry, llm=llm, options=RunOptions(reviewer_note=reviewer_note))
    pkg = inv.run()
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
                                                "model": pkg["agent"]["model"], "mode": pkg["agent"]["mode"]}, indent=2),
                                    encoding="utf-8")
    if not quiet:
        s = pkg["summary"]
        print(f"{pkg['incident_id']}: {s['headline']}")
        print(f"   root cause: {s['where']} | change {pkg['diagnosis']['root_cause'].get('change_id')} | "
              f"confidence {s['confidence']:.2f} ({s['confidence_level']}) | tools {pkg['usage']['tool_calls']} | "
              f"LLM calls {pkg['usage']['llm_calls']} | {pkg['usage'].get('wall_clock_seconds')}s")
        print(f"   -> {out / 'approval_package.html'}  (status {pkg['status']})")
    return pkg


def write_index(out_root: Path) -> None:
    from sentinel.render import render_index
    rows, totals = [], {"incidents": 0, "tool_calls": 0, "llm_calls": 0, "input_tokens": 0, "output_tokens": 0,
                        "cache_read_input_tokens": 0, "blocked_write_attempts": 0, "wall_clock_seconds": 0.0}
    models: dict[str, int] = {}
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
                     "llm_calls": u["llm_calls"]})
        totals["incidents"] += 1
        for k in totals:
            if k != "incidents" and isinstance(u.get(k), (int, float)):
                totals[k] += u[k]
        for m, n in (u.get("llm_models") or {}).items():
            models[m] = models.get(m, 0) + n
    (out_root / "index.html").write_text(render_index(rows), encoding="utf-8")
    totals["wall_clock_seconds"] = round(totals["wall_clock_seconds"], 2)
    decl = {"generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "agent_version": __version__,
            "models_used": models or {"none (offline deterministic mode)": 0}, "totals": totals,
            "external_services": (["Anthropic Messages API (api.anthropic.com) — receives only redacted evidence"]
                                  if models else ["none"]),
            "per_incident": rows}
    (out_root / "usage_declaration.json").write_text(json.dumps(decl, indent=2), encoding="utf-8")


def cmd_run(args) -> int:
    cfg, reg = _config(args), _registry(args)
    bundle = Path(args.bundle)
    if not (bundle / "signal.json").is_file():
        print(f"error: {bundle} is not an incident bundle (no signal.json). See docs/BUNDLE_FORMAT.md", file=sys.stderr)
        return 1
    llm = make_llm(cfg)
    try:
        investigate(bundle, Path(args.out), cfg, reg, llm, reviewer_note=args.note)
    except Exception as exc:
        print(f"{bundle.name}: FAILED {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    write_index(Path(args.out))
    return 0


def _bundles(root: Path) -> list[Path]:
    return sorted(p for p in root.iterdir() if p.is_dir() and not p.name.startswith("_") and (p / "signal.json").exists())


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
    return 0


def cmd_eval(args) -> int:
    from sentinel.evaluate import evaluate
    cfg, reg = _config(args), _registry(args)
    llm = make_llm(cfg)
    report = evaluate(Path(args.incidents), Path(args.out), cfg, reg, llm)
    print(json.dumps(report["aggregate"], indent=2))
    return 0


def cmd_decide(args) -> int:
    from sentinel.gate import record_decision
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
            print(f"bundle {bundle} not found; re-run manually with: python -m sentinel run --bundle <path> --note \"...\"")
            return 0
        cfg, reg = _config(args), _registry(args)
        print("re-investigating with the reviewer's note as guidance ...")
        investigate(bundle, Path(args.out), cfg, reg, make_llm(cfg), reviewer_note=args.note or "Reviewer requested more investigation")
        write_index(Path(args.out))
    else:
        from sentinel.render import render_html, render_markdown
        pkg = json.loads((out / "approval_package.json").read_text(encoding="utf-8"))
        (out / "approval_package.html").write_text(render_html(pkg), encoding="utf-8")
        (out / "approval_package.md").write_text(render_markdown(pkg), encoding="utf-8")
        write_index(Path(args.out))
    return 0


def cmd_serve(args) -> int:
    from sentinel.server import serve
    serve(Path(args.out), Path(args.incidents), args, host=args.host, port=args.port)
    return 0


def cmd_selftest_llm(args) -> int:
    try:
        import anthropic  # noqa: F401
    except ImportError:
        print("the anthropic SDK is not installed: pip install -r requirements.txt", file=sys.stderr)
        return 1
    from sentinel.devtools.mock_api import SCENARIOS
    from sentinel.devtools.selftest import run_all
    bundle = Path(args.bundle) if args.bundle else next(iter(_bundles(Path(args.incidents))), None)
    if bundle is None:
        print("no bundle found", file=sys.stderr)
        return 1
    print(f"LLM self-test on {bundle.name}: the real anthropic SDK and the real agent loop against a LOCAL MOCK of the")
    print("Messages API (no key, no network, no cost). The mock checks every request against the API's rules and")
    print("injects failure modes. It verifies plumbing and safe degradation, not diagnostic quality.\n")
    results = run_all(bundle)
    for r in results:
        print(f"{'PASS' if r['ok'] else 'FAIL'}  {r['scenario']:<24} {SCENARIOS[r['scenario']]}")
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
    from sentinel.bundle import Bundle
    b = Bundle(Path(args.bundle))
    print(f"bundle {b.bundle_id}: sources available = {b.available_sources()}")
    sig = b.signal
    missing = [k for k in ("component", "fired_at") if not sig.get(k)]
    for k in missing:
        print(f"  ERROR signal.json missing '{k}'")
    for n in b.notes:
        print(f"  note: {n}")
    print("OK" if not missing else "INVALID")
    return 0 if not missing else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="sentinel", description="Read-only incident investigation agent with a human approval gate.")
    ap.add_argument("--version", action="version", version=f"sentinel {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p, bundle=False):
        p.add_argument("--out", default="out", help="output directory (default: out)")
        p.add_argument("--incidents", default="incidents", help="directory of incident bundles")
        p.add_argument("--config", help="path to sentinel.toml (default: ./sentinel.toml if present)")
        p.add_argument("--mode", choices=["offline", "auto", "llm"],
                       help="offline (default): deterministic agent, no network; auto: add the Claude investigator "
                            "when credentials work; llm: require the Claude investigator")
        p.add_argument("--model", help="Claude model id (default claude-opus-5-5)")
        p.add_argument("--effort", choices=["low", "medium", "high", "xhigh", "max"])
        p.add_argument("--playbooks", action="append", help="extra playbook directory (repeatable)")

    p = sub.add_parser("run", help="investigate one incident bundle")
    p.add_argument("--bundle", required=True)
    p.add_argument("--note", help="reviewer guidance for a re-investigation")
    common(p)
    p.set_defaults(fn=cmd_run)
    p = sub.add_parser("run-all", help="investigate every bundle in --incidents")
    common(p)
    p.set_defaults(fn=cmd_run_all)
    p = sub.add_parser("eval", help="score packages against incidents/_answers (practice set only)")
    common(p)
    p.set_defaults(fn=cmd_eval)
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
    common(p)
    p.set_defaults(fn=cmd_serve)
    p = sub.add_parser("selftest-llm", help="test the Claude code path against a local mock API (no key needed)")
    p.add_argument("--bundle", help="bundle to use (default: the first one in --incidents)")
    p.add_argument("--incidents", default="incidents")
    p.set_defaults(fn=cmd_selftest_llm)
    p = sub.add_parser("validate-bundle", help="check an incident bundle")
    p.add_argument("bundle")
    p.set_defaults(fn=cmd_validate)
    args = ap.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
