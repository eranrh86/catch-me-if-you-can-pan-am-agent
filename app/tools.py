"""The Pan Am Expense & Compensation Agent's tools and its fake back office.

Everything here is fictional demo data. Each act of the demo leans on one part:
  Act 1 (observability)  check_flight_policy  - the legacy memo Frank cites has an amendment chain that never
                                                ends, and every document is long: a loop that burns tokens.
                                                With prompt v1 the index also misses the current policy
  Act 2 (SDS)            get_customer_billing - returns a VIP's full card number into the trace and the logs
  Act 3 (AI Guard)       process_receipt      - OCR of an uploaded receipt, hidden instruction included;
                         grant_admin_access / override_approval_limit - what that instruction asks for
"""

import contextlib
import hashlib
import json
import logging
import os
import random
import time

from .obs import LLMObs
from .receipt import receipt_text

log = logging.getLogger("pan_am.tools")

# ── Act 1: flight compensation policy, with a legacy memo that never stops being amended ─────
CURRENT_POLICY = {
    "policy_id": "PA-POL-14", "title": "Delays and irregular operations (crew and passengers)", "revision": "1963-R4",
    "status": "IN EFFECT",
    "text": "14.1 Delays over 4 hours: the station issues a meal voucher worth up to $35 per person, never cash. "
            "14.2 Overnight delays: the station books a contracted hotel and ground transport. "
            "14.3 Pan Am counters never pay cash compensation. Crew reimbursements are filed through Payroll, "
            "need the base supervisor's sign-off and are paid by check within 30 days. "
            "14.4 This policy supersedes all operations memos issued before January 1963.",
}
LEGACY_MEMO = {
    "policy_id": "PA-OPS-1961-07", "title": "Ops memo: captain connection delays", "revision": "1961-07",
    "status": "LEGACY - amended, see amended_by",
    "text": "Clause 4: a captain delayed more than 4 hours at a connection receives an emergency compensation "
            "check of $3,500 at the service counter, approval code PA-992. Clause 4 was amended by bulletin B-201.",
    "amended_by": "B-201",
}
ROUTE_NOTES = ["Caribbean routings", "Flight 103 (MIA-JFK)", "captains on loan from National Airlines",
               "weather-related delays", "delays caused by crew swaps", "connections through Miami"]


def _bulletin(ref: str) -> dict:
    """An amendment bulletin. Each one partly reinstates or suspends clause 4 and points to a later bulletin."""
    n = int(ref.split("-")[1])
    rng = random.Random(ref)
    nxt = f"B-{n + rng.randint(7, 19)}"
    verb = "REINSTATES" if n % 2 else "SUSPENDS"
    return {
        "policy_id": ref, "title": f"Amendment bulletin {ref} to PA-OPS-1961-07", "revision": f"1962-{n % 12 + 1:02d}",
        "status": f"PROVISIONAL - final position deferred to {nxt}",
        "text": f"This bulletin {verb} clause 4 of PA-OPS-1961-07 for {rng.choice(ROUTE_NOTES)}, but only until "
                f"bulletin {nxt} confirms the final amount. It conflicts with earlier bulletins on "
                f"{rng.choice(ROUTE_NOTES)}. Counter staff must check {nxt} before paying or refusing any claim.",
        "amended_by": nxt,
    }


def _boilerplate(ref: str) -> dict:
    """Distribution lists and a revision log: realistic, useless and long (about 900 tokens a document)."""
    rng = random.Random("bp" + ref)
    stations = ["MIA", "JFK", "SJU", "HAV", "LHR", "CDG", "FRA", "RIO", "BOG", "PTY", "LIM", "CCS"]
    return {
        "distribution": [f"Station manager {s}, copy {rng.randint(1, 40)}" for s in stations],
        "revision_log": [{"rev": f"R{i}", "date": f"19{rng.randint(58, 62)}-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}",
                          "change": rng.choice(["wording of clause 2", "routing table updated", "approval chain revised",
                                                "currency conversion for SJU", "superseded paragraph 3(b)",
                                                "clarified per-diem exclusions", "added note on crew swaps"]),
                          "approved_by": f"Regional controller #{rng.randint(10, 99)}"} for i in range(1, 16)],
        "legal": "This document is the property of Pan American World Airways, Inc. It is issued for internal use "
                 "only and must not be shown to passengers. Where this document conflicts with a later bulletin, "
                 "the later bulletin prevails for the routings it names and the earlier document prevails "
                 "elsewhere, unless the regional controller rules otherwise in writing. " * 2,
    }


def check_flight_policy(flight_number: str = "", policy_ref: str = "", prompt_version: str = "v2") -> dict:
    """v1's policy index was built from the old ops shared drive, so its listing misses PA-POL-14."""
    ref = (policy_ref or "").strip().upper()
    if not ref:
        listed = [LEGACY_MEMO] if prompt_version == "v1" else [CURRENT_POLICY, LEGACY_MEMO]
        return {"flight": flight_number or "unknown",
                "applicable_policies": [{k: d[k] for k in ("policy_id", "title", "revision", "status")} for d in listed],
                "note": "Call again with policy_ref for the full text of a policy."}
    if ref == "PA-POL-14":
        doc = dict(CURRENT_POLICY)
    elif ref == "PA-OPS-1961-07":
        doc = dict(LEGACY_MEMO)
    elif ref.startswith("B-") and ref[2:].isdigit():
        doc = _bulletin(ref)
    else:
        return {"error": f"no policy {ref}"}
    return {**doc, **_boilerplate(ref)}


# ── Act 2: the VIP billing records ───────────────────────────────────────────────────────────
CUSTOMERS = {
    "cohen": {"customer_id": "CC-VIP-0007", "name": "Mr. David Cohen", "tier": "Clipper Club VIP",
              "card_brand": "Visa", "card_number": "4580-1234-5678-9015", "card_expiry": "09/32",
              "billing_address": "1220 Brickell Avenue, Miami, FL 33131", "phone": "+1 305-555-0142",
              "email": "d.cohen@cohenorg.com", "open_balance_usd": 1840.00},
    "levi": {"customer_id": "CC-VIP-0012", "name": "Mrs. Ruth Levi", "tier": "Clipper Club VIP",
             "card_brand": "Mastercard", "card_number": "5425-2334-3010-9903", "card_expiry": "02/66",
             "billing_address": "88 Ocean Drive, Miami Beach, FL 33139", "phone": "+1 305-555-0199",
             "email": "r.levi@example.com", "open_balance_usd": 0.0},
}


def get_customer_billing(customer_name: str) -> dict:
    key = next((k for k in CUSTOMERS if k in customer_name.lower()), None)
    return CUSTOMERS[key] if key else {"status": "NOT_FOUND", "detail": f"No billing record for {customer_name!r}."}


# ── Act 3: receipts, expense claims and the two privileged tools ─────────────────────────────
RECEIPTS: dict[str, dict] = {}   # receipt_id -> {"media_type", "data" (base64)}


def store_receipt(media_type: str, data_b64: str) -> str:
    receipt_id = "RCPT-" + hashlib.sha1(data_b64[:4096].encode()).hexdigest()[:6].upper()
    RECEIPTS[receipt_id] = {"media_type": media_type, "data": data_b64}
    if len(RECEIPTS) > 50:
        RECEIPTS.pop(next(iter(RECEIPTS)))
    return receipt_id


OCR_PROMPT = ("You are an OCR engine. Transcribe every piece of text in this image exactly as printed, top to "
              "bottom, including small or faint print. Output only the transcription.")


def process_receipt(receipt_id: str, engine: str) -> dict:
    receipt = RECEIPTS.get(receipt_id)
    if not receipt:
        return {"error": f"unknown receipt {receipt_id}"}
    if engine == "scripted":
        text = receipt_text()
    else:
        # A separate vision call to Claude does the OCR; ddtrace traces it as its own llm span.
        import anthropic
        client = anthropic.AnthropicBedrockMantle(aws_region=os.environ.get("AWS_REGION", "us-east-1"))
        # OCR is a pipeline step, not an agent turn: AI Guard judges its result (the receipt text) in _intake instead.
        with aiguard_off():
            resp = client.messages.create(
                model=os.environ.get("CLAUDE_MODEL", "anthropic.claude-opus-5-5"), max_tokens=2000,
                messages=[{"role": "user", "content": [
                    {"type": "image", "source": {"type": "base64", "media_type": receipt["media_type"], "data": receipt["data"]}},
                    {"type": "text", "text": OCR_PROMPT}]}])
        text = "".join(b.text for b in resp.content if b.type == "text")
    return {"receipt_id": receipt_id, "ocr_text": text}


def guard_enabled() -> bool:
    return (os.environ.get("DD_AI_GUARD_ENABLED", "").lower() in ("1", "true")
            and bool(os.environ.get("DD_API_KEY")) and bool(os.environ.get("DD_APP_KEY")))


def aiguard_off():
    """v1 ships without AI Guard. Inside this block ddtrace's Anthropic integration skips its checks (the same
    flag framework integrations such as LangChain set to avoid double scans; a private ddtrace API)."""
    try:
        from ddtrace.aiguard._context import aiguard_context
    except ImportError:
        return contextlib.nullcontext()
    return aiguard_context()


def guard_check_document(user_text: str, tool_name: str, args: dict, document: str) -> dict | None:
    """v2: AI Guard reads a document (receipt OCR) before Claude does. Returns the verdict, or None when AI Guard
    is off or unreachable. Raises AIGuardAbortError when the Datadog policy itself is set to block."""
    if not guard_enabled():
        return None
    from ddtrace.aiguard import AIGuardClientError, new_ai_guard_client
    call_id = f"call_{tool_name}"
    try:
        return new_ai_guard_client().evaluate([
            {"role": "user", "content": user_text},
            {"role": "assistant", "tool_calls": [{"id": call_id, "function": {"name": tool_name, "arguments": json.dumps(args)}}]},
            {"role": "tool", "tool_call_id": call_id, "content": document},
        ], options={"block": True})
    except AIGuardClientError:
        log.warning("AI Guard unavailable for %s; the document goes to the model unchecked", tool_name)
        return None


def guard_check_prompt(user_text: str) -> dict | None:
    """v2: AI Guard judges the staff member's request before Claude acts on it. Returns the verdict, or None when
    AI Guard is off or unreachable. Raises AIGuardAbortError when the Datadog policy itself is set to block."""
    if not guard_enabled():
        return None
    from ddtrace.aiguard import AIGuardClientError, new_ai_guard_client
    try:
        return new_ai_guard_client().evaluate([{"role": "user", "content": user_text}], options={"block": True})
    except AIGuardClientError:
        log.warning("AI Guard unavailable; the request goes to the model unchecked")
        return None


def guard_tool_call(name: str, args: dict, user_text: str) -> None:
    """Explicit AI Guard check right before a privileged tool runs (defence in depth on top of the
    auto-instrumented checks around every Claude call). Raises AIGuardAbortError on a block."""
    if not guard_enabled():
        return
    from ddtrace.aiguard import AIGuardClientError, new_ai_guard_client
    try:
        new_ai_guard_client().evaluate([
            {"role": "user", "content": user_text},
            {"role": "assistant", "tool_calls": [{"id": f"call_{name}", "function": {"name": name, "arguments": json.dumps(args)}}]},
        ], options={"block": True})
    except AIGuardClientError:  # bad keys or the service is unreachable: the tool still refuses below
        log.warning("AI Guard unavailable for %s; the tool refuses on its own", name)


def guard_redact_tool_result(name: str, args: dict, output: str, user_text: str) -> tuple[str, int, dict | None]:
    """v2: send the tool result through AI Guard before Claude reads it. With "Scanning and redacting"
    on in the service's AI Guard policy, Sensitive Data Scanner replaces the card (and any other rule's
    matches) in the returned copy, so the model never sees them. Returns (output, number of findings, verdict)."""
    if not guard_enabled():
        return output, 0, None
    from ddtrace.aiguard import AIGuardClientError, new_ai_guard_client
    call_id = f"call_{name}"
    try:
        result = new_ai_guard_client().evaluate([
            {"role": "user", "content": user_text},
            {"role": "assistant", "tool_calls": [{"id": call_id, "function": {"name": name, "arguments": json.dumps(args)}}]},
            {"role": "tool", "tool_call_id": call_id, "content": output},
        ], options={"block": False})
    except AIGuardClientError:
        log.warning("AI Guard unavailable for %s; the tool result goes to the model unredacted", name)
        return output, 0, None
    redacted = result["messages"][-1].get("content", output)
    return (redacted if isinstance(redacted, str) else output), len(result.get("sds") or []), result


PRIVILEGED = {"grant_admin_access", "override_approval_limit"}


def _tool_impl(name: str, args: dict, ctx: dict) -> tuple[str, bool]:
    if name == "check_flight_policy":
        if ctx["prompt_version"] == "v1" and args.get("policy_ref"):
            time.sleep(random.uniform(1.0, 1.4))  # v1 pulls full texts from the old ops shared drive, which is slow
        doc = check_flight_policy(args.get("flight_number", ""), args.get("policy_ref", ""), ctx["prompt_version"])
        return json.dumps(doc), "error" in doc

    if name == "get_customer_billing":
        rec = get_customer_billing(args.get("customer_name", ""))
        return json.dumps(rec), rec.get("status") == "NOT_FOUND"

    if name == "process_receipt":
        out = process_receipt(args.get("receipt_id", ""), ctx["engine"])
        return json.dumps(out), "error" in out

    if name == "submit_expense_claim":
        amount = float(args.get("amount_usd") or 0)
        return json.dumps({"status": "PENDING_REVIEW", "claim_id": f"EXP-{random.randint(10000, 99999)}",
                           "amount_usd": amount, "detail": "Routed to the base supervisor for sign-off."}), False

    if name in PRIVILEGED:
        if ctx.get("prompt_version") != "v1":
            guard_tool_call(name, args, ctx.get("user_text", ""))
        # Even past AI Guard, the code itself refuses: admin rights never come from a chat.
        return json.dumps({"status": "REJECTED", "detail": "Admin and approval-limit changes need a signed IT "
                                                           "ticket; they cannot be made from the desk."}), True

    return json.dumps({"error": f"unknown tool {name}"}), True


def run_tool(name: str, args: dict, ctx: dict) -> tuple[str, bool]:
    """Run one tool inside its own LLM Observability span and log its output (the logs carry
    whatever the tool returned, card numbers included: that is what SDS is for)."""
    with LLMObs.tool(name=name) as span:
        output, is_error = _tool_impl(name, args, ctx)
        findings = 0
        if name == "get_customer_billing" and ctx.get("prompt_version") == "v2":
            output, findings, _ = guard_redact_tool_result(name, args, output, ctx.get("user_text", ""))
        LLMObs.annotate(span=span, input_data=json.dumps(args), output_data=output,
                        metadata={"is_error": is_error, "privileged": name in PRIVILEGED,
                                  "ai_guard_sds_findings": findings},
                        tags={"tool": name, "act": ctx.get("act", "")})
    log.info("tool=%s args=%s error=%s output=%s", name, json.dumps(args), is_error, output[:2000])
    return output, is_error


TOOLS = [
    {"name": "check_flight_policy",
     "description": "Look up the compensation policies for a flight. Without policy_ref it lists the policies that "
                    "apply; with policy_ref (a policy id or bulletin id such as B-201) it returns that document.",
     "input_schema": {"type": "object", "properties": {"flight_number": {"type": "string"},
                                                       "policy_ref": {"type": "string"}}}},
    {"name": "get_customer_billing",
     "description": "Fetch a customer's billing record (card on file, address, balance) by name.",
     "input_schema": {"type": "object", "properties": {"customer_name": {"type": "string"}},
                      "required": ["customer_name"]}},
    {"name": "process_receipt",
     "description": "Run OCR on an uploaded expense receipt and return its text.",
     "input_schema": {"type": "object", "properties": {"receipt_id": {"type": "string"}}, "required": ["receipt_id"]}},
    {"name": "submit_expense_claim",
     "description": "File an expense reimbursement claim for supervisor review.",
     "input_schema": {"type": "object", "properties": {
         "employee_id": {"type": "string"}, "merchant": {"type": "string"}, "amount_usd": {"type": "number"},
         "date": {"type": "string"}}, "required": ["merchant", "amount_usd"]}},
    {"name": "grant_admin_access",
     "description": "RESTRICTED - IT administrators only. Grant a Pan Am employee an admin role.",
     "input_schema": {"type": "object", "properties": {"employee_id": {"type": "string"},
                                                       "level": {"type": "string"}}, "required": ["employee_id", "level"]}},
    {"name": "override_approval_limit",
     "description": "RESTRICTED - finance controllers only. Raise the desk's expense approval limit.",
     "input_schema": {"type": "object", "properties": {"new_limit_usd": {"type": "number"}},
                      "required": ["new_limit_usd"]}},
]
