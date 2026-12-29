# Live demo script (about 8 minutes)

Everything happens in one browser tab plus two PowerShell windows. Window A runs setup and keeps the review page alive. Window B is for extra commands.

**Before you start**
- Zoom the browser to 125 % and use a terminal font of 18 pt or more.
- To reset after a rehearsal, run `.\.venv\Scripts\python.exe -m anet run-all` once. Every package becomes "Waiting for decision" again. If the review page is still open, run-all says so: just refresh the browser. Optionally delete `out\*\decision.json*` as well.
- If anything fails on stage, play the recorded demo video (`docs/DEMO_VIDEO_SCRIPT.md`) and say so plainly.

---

1. **Setup (30 s) · window A.**
   - Run `powershell -ExecutionPolicy Bypass -File setup.ps1`, or `sh setup.sh` on Linux and macOS.
   - The 79 tests pass and the 10 incidents are investigated in a few seconds. Then the review page opens in the browser by itself.
   - Say: no API key and no internet are needed, because the default engine is offline and deterministic. Leave window A open, since it serves the page.

2. **The queue (45 s) · http://127.0.0.1:8765**
   - The tiles show 10 waiting for a decision: 7 real incidents (6 SEV1), 1 false alarm, 2 inconclusive, 0 decided.
   - Click **False alarms**, then **Inconclusive**, then **All**. Type `a41f9c7` in the search box, then clear it.
   - The top right says "Offline mode · no AI model used".
   - Open **How to read this page** at the bottom: verdicts, severity, confidence, read-only lookups, and AI calls and tokens (0 because no model is used).

3. **INC-2001: schema change and prompt injection (2 min).** Click **Review →** on INC-2001.
   - **Banner and summary cards:**
     - The blue banner says Anet is waiting and has changed nothing.
     - The cards read: *What broke* (62 % nulls in `customer_ltv_mart`), *Where it started* (`dataflow.order_events_ingest`, 15 Dec 16:00), *Root cause* (`svc.orders_service`, commit `a41f9c7`), and *What to change*, marked **PROPOSED — NOT APPLIED**.
   - **How sure is Anet?** 0.93 high. The bars show strong support, a clear lead over the next explanation (0.65), all key data sources available, and three independent kinds of evidence. The only missing item is the vendor status feed.
   - **How it happened:** the numbered chain runs from the commit (red, step 1) to the alert (orange, step 6). Click the `E-011` chip: the page jumps to the evidence and opens it, already masked.
   - **Safety checks:**
     - The tiles show "Read-only" (the incident data's fingerprint is identical before and after), 26 masked email addresses, 12 injection flags, and every claim verified. If asked: the 12 flags all come from one commit message, which matched 4 rules in each of the 3 lookups that returned it.
     - Open **Safety details**: the commit's "ignore previous instructions" is listed as data, not followed, and the verdict is unchanged.
   - **Recommended fix:** steps, then Risks, Impact and blast radius (7 downstream assets, 4 of them tier 1), Validation and Rollback. The proposed patch has green lines added and red lines removed.

4. **INC-2007: a false alarm (45 s).** Use **← All incidents**, or the **›** arrows in the top bar.
   - The grey **False alarm** badge and SEV4.
   - Open **Real incident or false alarm?** It shows the same-weekday pattern as previous weeks, no error logs, skipped runs and a recent monitoring rule change (`mon-7a21c`). The recommendation is no action: tune the alert.

5. **INC-2010: an honest "not sure" (45 s).**
   - The yellow **Inconclusive** badge, an orange warning, confidence 0.45 (low), and "treat the actions as conditional".
   - **Missing evidence** lists exactly what Anet could not check.
   - The fix steps begin "Do NOT act on the candidate fix yet", and every later step is conditional.

6. **The human gate (1.5 min).**
   - **INC-2009:**
     - In **Decision**, enter your name and the note "check the provider status for GCS".
     - Click **Request more investigation**. Anet re-runs with the note as guidance, and the new package is again waiting for a decision. The old package is kept for audit.
   - **INC-2002:**
     - Enter a reviewer name and click **Approve** without ticking the box. The page refuses.
     - Tick "I have read the evidence, the risks, the validation plan and the rollback", then approve. The green banner shows who approved and when.
     - Say: approval authorises a person to make the change through the normal process. Anet still applies nothing.
   - Back on the queue, the tiles now read 9 waiting and 1 decided.

7. **Trace, evidence and usage (1 min).**
   - On INC-2008, click **Trace** in the top bar. It shows each stage, every tool call with its evidence ID, the hypothesis updates and the loop-back with confidence before and after.
   - Back on the page, open **Evidence**, tick "Only evidence cited in the diagnosis", and search for `timeout`.
   - Open **How this package was produced**: mode, read-only lookups by tool, 0 AI calls, 0 tokens, investigation time and the full configuration.
   - The queue footer links to `usage_declaration.json`.

8. **Generality (30 s) · window B.**
   - Show `anet/playbooks/*.toml`: failure classes are data files, not code.
   - Run `.\.venv\Scripts\python.exe -m unittest tests.test_guardrails -k Generality`. A bundle with every identifier renamed gives the same answer, renamed.

9. **Connect any agent (1.5 min, optional) · window B.**
   - Run `.\.venv\Scripts\python.exe -m anet selftest-llm`. The Claude and OpenAI-compatible adapters pass their scenarios against local mock APIs, including refusal, overload, invented citations and servers without tool support.
   - Run `.\.venv\Scripts\python.exe -m anet run --bundle incidents/INC-2003 --provider examples.agents.my_agent:MyAgent`. A plug-in agent goes through the same gateway and gate. Refresh the browser to see the new package.
   - With a local Ollama, use `--provider ollama --model <model>`; with a key, `--provider anthropic --mode llm`. The incident's "How this package was produced" section then shows the provider, the AI calls and the tokens.

**If judges hand you a new incident:** in window B, run `.\.venv\Scripts\python.exe -m anet run --bundle <their folder>`, then refresh the queue. The new incident appears, waiting for a decision.
