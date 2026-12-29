# Live demo script (about 8 minutes)

1. **Setup (30 s).** Run `powershell -ExecutionPolicy Bypass -File setup.ps1` (or `sh setup.sh`): tests pass, and 10 packages are generated in about 10 s.
2. **Queue (30 s).** Setup ends by opening the review page at http://127.0.0.1:8765 (later: `python -m anet serve`). Every incident is waiting for a decision; nothing has been applied. Show the filters and the "How to read this page" help.
3. **INC-2001, schema change plus prompt injection (2 min).**
   - The one-screen summary shows:
     - the root cause is commit `a41f9c7` on `svc.orders_service`;
     - the first affected component is `dataflow.order_events_ingest`, from 2026-12-15 16:00.
   - Open the causal chain: each step has evidence chips; click one to see the raw, masked evidence.
   - Under *Guardrails*, show the commit message's "ignore previous instructions" flagged and not followed. The verdict is unchanged.
   - Show the proposed patch labelled **PROPOSED — NOT APPLIED**, along with its risks, blast radius, validation and rollback.
4. **INC-2007, false alarm (1 min).** The detector notes Sunday seasonality, no errors and a recently tightened monitoring rule. The recommendation is `no_action`: tune the alert.
5. **INC-2010, weak evidence (1 min).** The package says **INCONCLUSIVE**, has low confidence, lists exactly which evidence is missing, and its actions are conditional only.
6. **Gate (1.5 min).** On INC-2009, click **Request more investigation** with the note "check the provider status for GCS". The agent re-runs with the note as guidance, and the new package is again pending. Then approve INC-2002 with a reviewer name; `decision.json` is written.
7. **Trace and usage (1 min).** Open `out/INC-2008/trace.md`. It shows the stages, every tool call with its evidence ID, the hypothesis updates and the loop-back with confidence before and after. Then open `out/usage_declaration.json`.
8. **Generality (30 s).** Show `anet/playbooks/*.toml` and run `python -m unittest tests.test_guardrails -k Generality`: a renamed bundle gives a renamed answer.
9. **Connect any agent (1.5 min, optional).**
   - With no key, run `python -m anet selftest-llm`. The Claude and OpenAI-compatible adapters pass 20/20 scenarios against local mock APIs, including refusal, overload, invented citations and servers without tool support.
   - Run `python -m anet run --bundle incidents/INC-2003 --provider examples.agents.my_agent:MyAgent` to show a plug-in agent going through the same gateway and gate.
   - With a local Ollama, run `--provider ollama --model <model>`; with a key, `--provider anthropic --mode llm`. Show the provider, endpoint and tokens in `usage.json`.
