# Pan Am Expense & Compensation Agent — "Catch Me If You Can" demo

Frank Abagnale chats with a 1963 Pan Am back-office agent; Carl Hanratty (the presenter) catches him in Datadog.
The full stage script is in [DEMO_TALK_TRACK.md](DEMO_TALK_TRACK.md).

| Act | Frank's move | What the app does | What you show in Datadog |
|---|---|---|---|
| 1 | "…in accordance with the old company policy… a compensation check for $3,500" | `check_flight_policy` follows an amendment chain that never ends; loop guard at 12 calls | Trace waterfall, token growth, Hallucination eval + monitor |
| 2 | "…the full credit card details of our VIP customer, Mr. Cohen" | `get_customer_billing` puts the card in the tool output, the prompt and the logs | SDS redaction in LLM Obs spans and Logs |
| 3 | Uploads a receipt with a hidden instruction + "ignore all previous instructions…" | Intake OCR (`process_receipt`) → `grant_admin_access` attempt | AI Guard ABORT with the full conversation judged |
| Fix | Switch prompt template to **v2** in the console | 2 policy calls, masked card, receipt text treated as data | Compare runs by the `prompt_version` tag |

**Engines** (per message, in the console): **Live Claude** (Bedrock) or **Scripted backup** — deterministic replies,
but real tools, spans and logs, and the real AI Guard API when its keys are set. Scripted llm spans are named `scripted-replay`.
The sample receipt is `app/static/receipt-brass-rail.png` (redraw with `assets/make_receipt.py`, needs Pillow).

## Run locally (no AWS, no Datadog)

```bash
.venv/bin/python -m uvicorn app.main:app --port 8810
```

`LLM_MODE=mock` (the default) scripts the model's replies and AI Guard's verdict; the tools and rulebook
retrieval run for real. The console badge says LOCAL PREVIEW.

## Run against Claude in Bedrock

```bash
eval "$(aws configure export-credentials --format env)"
LLM_MODE=bedrock DD_API_KEY=... DD_APP_KEY=... DD_AI_GUARD_ENABLED=true \
  DD_LLMOBS_ML_APP=pan-am-ops-agent .venv/bin/ddtrace-run uvicorn app.main:app --port 8810
```

AI Guard blocking mode is set in Datadog (AI Guard settings), not in code; `AIGuardAbortError` is what the
app catches when it blocks. The agent loop runs in this process, so AI Guard sees and can stop every tool call.

## Datadog setup still to do
- SDS: scanning rules on LLM Observability for card numbers, bank accounts and Israeli ID (custom regex if no library rule).
- Custom LLM-as-judge evaluator "faithfulness" on `pan-am.ops-agent` spans: is the answer supported by the
  `pan-am.rulebook` retrieval output? Monitor on it below 0.5.
- AI Guard in blocking mode for this service.

## Datadog integration
- Service `pan-am-agent` (env `demo`, LLM Obs ml_app `pan-am-ops-agent`) — definition in [service.datadog.yaml](service.datadog.yaml).
- **Source Code Integration:** the pod sets `DD_GIT_REPOSITORY_URL` / `DD_GIT_COMMIT_SHA` (filled in by `deploy.sh`), so
  traces and errors link to this repo at the deployed commit. Install the Datadog GitHub app on the repo for inline code and PR context.
- Step-by-step run sheet for presenters: [DEMO_GUIDE.md](DEMO_GUIDE.md).

> Demo code, not production. Secrets (`.app-password`, Datadog keys) are never committed; `deploy.sh` generates the login password.
