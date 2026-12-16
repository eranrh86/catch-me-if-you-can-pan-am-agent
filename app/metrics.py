"""Demo metrics (pan_am.*) for the story dashboard, tagged with what the LLM Obs metrics can't carry:
act, prompt_version, engine and outcome. Sent straight to the Datadog metrics API with the app's
DD_API_KEY (the cluster Agent only takes DogStatsD on a host socket this pod doesn't mount).
Without a key this does nothing."""

import json
import logging
import os
import re
import threading
import time
import urllib.request

log = logging.getLogger("pan_am.metrics")
CARD = re.compile(r"\b\d{4}[- ]\d{4}[- ]\d{4}[- ]\d{4}\b")
COUNT, GAUGE = 1, 3


def outcome_of(events: list[dict]) -> str:
    kinds = {e["type"] for e in events}
    for kind in ("blocked", "flagged", "refused", "loop_guard", "error"):
        if kind in kinds:
            return kind
    return "answered"


def record_turn(stats: dict, events: list[dict]) -> None:
    key = os.environ.get("DD_API_KEY")
    if not key:
        return
    replies = " ".join(e["text"] for e in events if e["type"] == "text")
    verdicts = [e for e in events if e["type"] in ("blocked", "flagged")]
    tags = [f"act:{stats['act'] or 'none'}", f"prompt_version:{stats['prompt_version']}", f"engine:{stats['engine']}",
            f"outcome:{outcome_of(events)}", f"service:{os.environ.get('DD_SERVICE', 'pan-am-agent')}",
            f"env:{os.environ.get('DD_ENV', 'demo')}"]
    now = int(time.time())
    series = [(COUNT, "pan_am.turn.count", 1, tags),
              (GAUGE, "pan_am.turn.latency_ms", stats["latency_ms"], tags),
              (GAUGE, "pan_am.turn.llm_calls", stats["llm_calls"], tags),
              (GAUGE, "pan_am.turn.tool_calls", stats["tool_calls"], tags),
              (GAUGE, "pan_am.turn.input_tokens", stats["input_tokens"], tags),
              (GAUGE, "pan_am.turn.output_tokens", stats["output_tokens"], tags),
              (COUNT, "pan_am.card_numbers_in_reply", len(CARD.findall(replies)), tags)]
    for v in verdicts:
        blocked = v["type"] == "blocked" and not v.get("simulated")
        series.append((COUNT, "pan_am.ai_guard.verdicts", 1, tags + [
            f"action:{v.get('action', '').lower()}", f"blocked:{str(blocked).lower()}",
            f"simulated:{str(bool(v.get('simulated'))).lower()}"] + [f"rule:{t}" for t in v.get("tags") or []]))
    body = {"series": [{"metric": name, "type": kind, "tags": t, "points": [{"timestamp": now, "value": value}],
                        **({"interval": 10} if kind == COUNT else {})} for kind, name, value, t in series]}
    threading.Thread(target=_send, args=(key, body), daemon=True).start()


def _send(key: str, body: dict) -> None:
    site = os.environ.get("DD_SITE", "datadoghq.com")
    req = urllib.request.Request(f"https://api.{site}/api/v2/series", json.dumps(body).encode(),
                                 {"Content-Type": "application/json", "DD-API-KEY": key})
    try:
        urllib.request.urlopen(req, timeout=10).read()
    except Exception as e:  # never let metrics break a demo turn
        log.warning("metric submit failed: %s", e)
