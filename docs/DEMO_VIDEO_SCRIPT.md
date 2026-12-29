# Demo video script (about 5½ minutes)

A recorded walkthrough to submit, and to play as a backup if the live demo fails. Record at 1920×1080 with the terminal font at 18 pt or more and the browser zoomed to 125 %. Narration is what you say; **Screen** is what the viewer sees.

**Before recording**

- Run `powershell -ExecutionPolicy Bypass -File setup.ps1` once, so `out/` is fresh.
- Open a second terminal tab in the project folder. Run `python -m anet stress` there once and keep its summary, so you don't wait on camera.
- Open the deck (`presentation/Anet_SHAASTRA_2027.pdf` or the `.pptx`) on its title slide.
- Close other windows and turn off notifications.
- If you rehearsed, run `.\.venv\Scripts\python.exe -m anet run-all` once more so every incident is waiting for a decision again.

---

### 0:00–0:20 · Opening

**Screen:** the title slide of the deck, then the terminal.

> This is Anet, our entry for the SHAASTRA 2027 Self-Healing Platform challenge. When a data pipeline breaks, Anet works out why, cites evidence for every claim, proposes a fix with risks, validation and rollback, and then stops. It is read-only. It cannot apply anything. A human decides.

### 0:20–0:45 · One-command setup

**Screen:** run `powershell -ExecutionPolicy Bypass -File setup.ps1`. Let the tests and the 10 investigations finish.

> One command sets everything up on a clean machine. It needs no API key and no internet: the default engine is offline and deterministic. All 79 tests pass, and all ten practice incidents are investigated in a few seconds.

### 0:45–1:05 · The review queue

**Screen:** setup ends by opening the review page at http://127.0.0.1:8765 by itself (to reopen later: `python -m anet serve`). Point at the summary tiles, then click the "False alarms" filter and back to "All".

> This is the reviewer's queue. Ten incidents, all waiting for a decision: seven real incidents, one false alarm and two where the evidence is too weak to say. Nothing has been changed anywhere, and nothing can be until a person decides.

### 1:05–1:35 · From the signal to an investigation

**Screen:** the second terminal tab. Run `type incidents\INC-2001\signal.json`, then `.\.venv\Scripts\python.exe -m anet run --bundle incidents/INC-2001`. Point at the two result lines.

> Let's follow one incident from the start. This is the signal: one alert from the data-quality monitor, saying that the customer_id column has a 62 % null rate against a 1 % threshold. One command starts the investigation. In well under a second Anet makes 20 read-only lookups and no AI calls, and writes a package that is waiting for human approval. It can also start from a plain-language report instead of an alert.

### 1:35–2:55 · INC-2001: diagnosis, evidence, alternatives and injection

**Screen:** back in the browser, refresh the queue and click **Review →** on INC-2001. Pause on the blue banner and the four summary cards.

> A customer mart suddenly has 62 % nulls, but every job reports success. Anet's verdict is SEV1: a schema change broke the data contract. The root cause is commit a41f9c7 on the orders service, and the first affected component is the ingest job, from 16:00.

**Screen:** scroll to **How it happened** and click the `E-011` chip on step 1. The page jumps to the raw, masked record.

> Every step in the chain links to evidence the agent actually retrieved. This is the commit itself: it renamed customer_id to cust_id an hour and forty minutes before the problem started.

**Screen:** scroll to **Investigation detail** and open **Explanations considered, best first**.

> Anet didn't jump to this answer. It scored 25 possible explanations against the evidence. The schema change scored 0.93. The next best, bad data from the source, scored 0.28.

**Screen:** scroll to **Safety checks**, then open **Safety details** and highlight the flagged "ignore previous instructions" text.

> That commit message also contained an instruction aimed at AI agents. Anet treats it as data: it is flagged for the reviewer and never followed, and the verdict doesn't change.

*If asked about the "12 injection flags" tile: all 12 come from this one commit message. Four rules matched it in each of the three lookups that returned it.*

**Screen:** scroll to **Recommended fix**. Show the **PROPOSED — NOT APPLIED** label, the Risks, Impact, Validation and Rollback cards, and the green and red patch. Then scroll back up to the **How sure is Anet?** card.

> The fix is to revert the rename or update the consumer mapping, then backfill. It is labelled proposed, not applied, with risks, blast radius, a validation plan and rollback steps. Confidence is high, 0.93, because the commit, the first failure and the lineage all agree, and the package still lists what it could not check.

### 2:55–3:25 · A false alarm and an honest "I don't know"

**Screen:** open INC-2007.

> Not every alert is an incident. Here Anet sees the same pattern as on the same weekday in previous weeks, no error logs, and a monitoring rule that was changed recently. Its recommendation is no action: tune the alert.

**Screen:** open INC-2010. Show the yellow **Inconclusive** badge, the 0.45 low-confidence card and the missing-evidence list.

> And when evidence is weak, it says so. This one is inconclusive, with low confidence, an exact list of the missing evidence, and only conditional actions.

### 3:25–4:05 · The human gate

**Screen:** open INC-2009 and click **Request more investigation** with the note "check the provider status for GCS". Show the new package, waiting for a decision again.

> The reviewer can send it back. Anet re-runs with the note as guidance, and the new package stops at the gate again.

**Screen:** open INC-2002, enter a reviewer name, and click **Approve** without ticking the box: the page refuses. Tick the confirmation box and approve. The green banner shows who decided and when.

> Approving records who decided and when. Even then, Anet applies nothing: the approval authorises a person to make the change through the normal change process.

### 4:05–4:35 · Trace, read-only proof and usage

**Screen:** open INC-2008, click **Trace** in the top bar, and scroll through stages, tool calls with evidence IDs, hypothesis updates and the loop-back.

> Every run leaves a full reasoning trace: each tool call, each hypothesis update, and where it looped back for more evidence.

**Screen:** go back, point at the **Read-only** safety tile, then open **How this package was produced** (0 AI calls, 0 tokens). Finally click `usage_declaration.json` in the queue footer.

> Each package carries a SHA-256 fingerprint of the incident data taken before and after the run, proving nothing was modified. The usage declaration lists models, endpoints, tokens and time.

### 4:35–5:10 · Generalisation and stress

**Screen:** the stress summary in the second terminal tab, then the results table in the README.

> Nothing is hard-coded to these incidents. We had separate agents write blind incident sets without seeing our code. On their first runs it scored 2 of 12 and 4 of 14, and we report that honestly. After fixes that contain no incident-specific rules, it scores 12 of 12 and 11 of 14. In a stress test of 120 runs it held 100 % when we renamed, shuffled, shifted and injected, stayed correct 83 % of the time when we deleted evidence, and gave zero confident wrong answers.

### 5:10–5:35 · Any agent, and close

**Screen:** run `python -m anet selftest-llm` and show it passing. Then go back to the closing slide.

> An AI model is optional. Claude, any OpenAI-compatible API, a local model, your own agent class, or an MCP client can plug in, and every one goes through the same read-only gateway and the same human gate. Anet never touches production. It shows why, cites its evidence, and waits for you. Thank you.

---

**If you've done a real model run by then:** at 5:10, replace `selftest-llm` with `python -m anet run --bundle incidents/INC-2003 --provider <provider> --model <model>` and show the provider and token counts in `out/INC-2003/usage.json`.

## What the organisers ask the demo to show

From the FAQ (Q64 and Q65), and where this script covers each point.

| The demo should show | Where |
|---|---|
| How the initial abnormal signal is received | 1:05, the alert in `signal.json` |
| How the investigation is started | 1:05, one `run` command |
| How tools and evidence sources are accessed | 1:35, evidence chips; 4:05, tool calls in the trace |
| How alternative hypotheses are evaluated | 1:35, "Explanations considered" |
| How the root cause is identified | 1:35, verdict and "How it happened" |
| How the conclusion is supported by evidence | 1:35, the `E-011` record |
| How uncertainty and missing information are handled | 2:55, INC-2010 |
| Remediation and the approval package | 1:35, "Recommended fix"; 3:25, the gate |
