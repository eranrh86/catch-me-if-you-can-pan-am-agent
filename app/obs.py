"""LLM Observability, or a no-op stand-in when it is off (local preview without a Datadog key)."""

import contextlib
import os

from ddtrace.llmobs import LLMObs as _LLMObs

ENABLED = bool(os.environ.get("DD_API_KEY")) or os.environ.get("DD_LLMOBS_ENABLED") == "1"

if ENABLED and not _LLMObs.enabled:
    # Under ddtrace-run (the container) this is already done from the DD_LLMOBS_* env vars.
    _LLMObs.enable(
        ml_app=os.environ.get("DD_LLMOBS_ML_APP", "pan-am-ops-agent"),
        agentless_enabled=bool(os.environ.get("DD_API_KEY")) and not os.environ.get("DD_AGENT_HOST"),
        site=os.environ.get("DD_SITE", "datadoghq.com"),
    )


# A turn AI Guard blocks is AI Guard doing its job, but ddtrace finishes that ai_guard span as an error
# (AIGuardAbortError escapes it). Blocked evaluations sent as error spans never reached the AI Guard detection
# rules (2026-11-23: not even the built-in "Data exfiltration attempts" rule), so they are sent as normal spans.
if ENABLED:
    from ddtrace.trace import TraceFilter, tracer

    class _AIGuardBlockIsNotAnError(TraceFilter):
        def process_trace(self, trace):
            for span in trace:
                if span.name == "ai_guard" and span.error and \
                        str(span.get_tag("error.type") or "").endswith("AIGuardAbortError"):
                    span.error = 0
                    for key in ("error.type", "error.message", "error.stack", "error.file", "error.handling",
                                "error.fingerprint"):
                        span.remove_tag(key)
            return trace

    tracer.configure(trace_processors=[_AIGuardBlockIsNotAnError()])


class _Off:
    """Same calls as LLMObs, does nothing."""

    def __getattr__(self, _name):
        def span(*_a, **_k):
            return contextlib.nullcontext()
        return span

    def annotate(self, *_a, **_k):
        pass


LLMObs = _LLMObs if ENABLED else _Off()
