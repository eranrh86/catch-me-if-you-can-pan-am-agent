# AI Guard signals stopped being generated for pan-am-agent (env:demo) — request for the AI Guard team

**Where to post:** the AI Guard team channel / ticket. Fill in the org ID from Organization Settings.

## Symptom
AI Guard evaluates and blocks correctly (policy "Block unsafe"), AI Guard spans are indexed, but **no security signal is created any more**.
Signals worked until **2026-11-24 13:06 UTC**, then stopped. The same app image, tracer, Agent, detection rules and policy are still in place.
Last 20 minutes on 2026-12-16: **24 `@ai_guard.action:DENY` spans, 0 signals** (AI Guard → Signals, all filters cleared, 1 month range shows only the old ones).

## What changed in the spans (the only difference found)
A working signal from 2026-11-24 matched the **root request span** (`POST /api/chat`), which carried server-side enrichment:
`_dd.ai_guard.enabled:1`, `@ai_guard.action`, `@ai_guard.attack_categories`, `@ai_guard.blocked`, `@ai_guard.calling_service:pan-am-agent`, `http.client_ip`, `network.client.ip`.
Root spans today carry only `@ai_guard.event:true` (set by the tracer), none of the enrichment fields. The child `ai_guard` spans are complete and unchanged
(`DENY`, `blocked:true`, `data-exfiltration` / `policy-evasion`, `redacted:"false"`, `ingestion_reason:aiguard`).
The built-in rule `def-000-ocx` ("Attack detected", enabled) requires `@_dd.ai_guard.enabled:1`, so it cannot match either.

## Ruled out
- Tracer: ddtrace 4.17.2 on both dates. Agent: 7.80.1, helm release unchanged since 2026-09-06, container tags resolved.
- App image `20261124-084226` unchanged. Retention filter "AI Guard spans" (`resource_name:ai_guard`, 100%/100%) unchanged since 2026-11-09; root and child spans are both retained.
- AI Guard service policy for pan-am-agent / env:demo: Block unsafe, Sensitive data scanning "Scanning and redacting" (both overridden); the audit trail shows its last change on 2026-11-23 18:02 UTC, before the working signals.
- Custom `application_security` rules (env+service grouping, version history identical to the versions that fired on Nov 23–24) and a fresh probe rule on `@ai_guard.event:true` also produce nothing.
- Audit trail: no org-level change between 2026-11-24 and 2026-12-16 other than my own rule edits today (made after the stop).

## Questions
1. What produces the root-span enrichment (`_dd.ai_guard.enabled` and the copied `ai_guard.*` fields) and could it have stopped for this org/service after 2026-11-24 ~13:00 UTC?
2. Is there an org/service-level switch (AAP entitlement, AI Guard signals flag, service configuration state) that could have been reset?

## Demo impact
Demo works without signals; Investigate and APM traces show every DENY. Signals are the missing "alert" beat.
