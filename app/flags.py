"""Datadog Feature Flags (OpenFeature) for the online experiment on the Agent Observability insight.

The flag is evaluated per conversation: its id is the OpenFeature targeting key and the `subject_identifier`
tag on the agent span, so the experiment can join exposures to the policy-loop evaluation. Off (always the
default) when there is no Datadog API key, such as the local preview, or until the provider has its config.
"""

import logging
import os

log = logging.getLogger("pan-am.flags")

POLICY_LIMIT_FLAG = "pan-am-policy-lookup-limit"

_client = None
if os.environ.get("DD_API_KEY"):
    try:
        from ddtrace.openfeature import DataDogProvider
        from openfeature import api

        api.set_provider(DataDogProvider())  # polls its config in the background; defaults until it arrives
        _client = api.get_client()
    except Exception:  # an experiment must never take the agent down
        log.exception("Datadog feature flags unavailable; every conversation gets the control prompt")


def policy_limit_on(subject: str) -> bool:
    if _client is None:
        return False
    from openfeature.evaluation_context import EvaluationContext

    try:
        return _client.get_boolean_value(POLICY_LIMIT_FLAG, False, EvaluationContext(targeting_key=subject))
    except Exception:
        log.exception("flag %s failed for %s; using control", POLICY_LIMIT_FLAG, subject)
        return False
