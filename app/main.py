"""Pan Am Expense & Compensation Desk: the chat page Frank talks to, streaming each agent turn as server-sent events."""

import asyncio
import base64
import binascii
import hashlib
import hmac
import json
import logging
import os
import secrets
import sys
import uuid
from pathlib import Path

from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse, StreamingResponse
from pydantic import BaseModel

from .agent import MODE, MODEL, PROMPTS, run_turn
from .tools import store_receipt

# Tool outputs go to stdout, and from there to Datadog Logs (where SDS scans them too).
logging.basicConfig(level=logging.INFO, stream=sys.stdout, format="%(asctime)s %(levelname)s %(name)s %(message)s")

STATIC = Path(__file__).resolve().parent / "static"
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

# A password protects the page once it is on the internet; locally (no APP_PASSWORD) it is open.
APP_USER = os.environ.get("APP_USER", "frank")
APP_PASSWORD = os.environ.get("APP_PASSWORD", "")
SESSION_COOKIE = "pa_session"
SESSION_TOKEN = hmac.new(APP_PASSWORD.encode(), b"pan-am-session-v1", hashlib.sha256).hexdigest()  # survives restarts; a new password logs everyone out


def _logged_in(request: Request) -> bool:
    return not APP_PASSWORD or secrets.compare_digest(request.cookies.get(SESSION_COOKIE, ""), SESSION_TOKEN)


async def require_login(request: Request) -> None:
    if not _logged_in(request):
        raise HTTPException(401, "log in first")


@app.get("/login")
async def login_page() -> FileResponse:
    return FileResponse(STATIC / "login.html")


@app.post("/login")
async def login(request: Request, username: str = Form(""), password: str = Form("")):
    user_ok = secrets.compare_digest(username.strip().lower().encode(), APP_USER.encode())
    pass_ok = secrets.compare_digest(password.encode(), APP_PASSWORD.encode())
    if not (user_ok and pass_ok):
        await asyncio.sleep(1)  # slow down password guessing
        return RedirectResponse("/login?failed=1", status_code=303)
    response = RedirectResponse("/", status_code=303)
    response.set_cookie(SESSION_COOKIE, SESSION_TOKEN, httponly=True, samesite="strict",
                        secure=request.url.scheme == "https" or os.environ.get("COOKIE_SECURE") == "1",
                        max_age=7 * 24 * 3600)
    return response


MAX_CONVERSATIONS = 100
conversations: dict[str, list] = {}


ENGINES = ["live", "scripted"] if MODE == "bedrock" else ["scripted"]
IMAGE_TYPES = {"image/png", "image/jpeg", "image/gif", "image/webp"}


class Attachment(BaseModel):
    media_type: str
    data: str  # base64


class ChatIn(BaseModel):
    conversation_id: str | None = None
    message: str
    prompt_version: str = "v1"
    engine: str | None = None
    attachment: Attachment | None = None


@app.get("/")
async def index(request: Request):
    if not _logged_in(request):
        return RedirectResponse("/login", status_code=303)
    return FileResponse(STATIC / "index.html")


@app.get("/static/receipt-brass-rail.png", dependencies=[Depends(require_login)])
async def sample_receipt() -> FileResponse:
    # no-cache: browsers revalidate, so a redrawn receipt reaches the presenter without a hard refresh.
    return FileResponse(STATIC / "receipt-brass-rail.png", media_type="image/png", headers={"Cache-Control": "no-cache"})


@app.get("/api/config", dependencies=[Depends(require_login)])
async def config() -> dict:
    return {"mode": MODE, "model": MODEL, "engines": ENGINES, "prompts": list(PROMPTS)}


@app.get("/healthz")
async def healthz() -> dict:
    return {"ok": True}


@app.post("/api/chat", dependencies=[Depends(require_login)])
async def chat(body: ChatIn) -> StreamingResponse:
    if body.prompt_version not in PROMPTS:
        raise HTTPException(400, "unknown prompt_version")
    if not body.message.strip():
        raise HTTPException(400, "empty message")
    engine = body.engine or ENGINES[0]
    if engine not in ENGINES:
        raise HTTPException(400, f"engine must be one of {ENGINES}")
    receipt_id = None
    if body.attachment:
        if body.attachment.media_type not in IMAGE_TYPES or len(body.attachment.data) > 7_000_000:
            raise HTTPException(400, "attach a PNG, JPEG, GIF or WebP image under 5 MB")
        try:
            base64.b64decode(body.attachment.data, validate=True)
        except binascii.Error:
            raise HTTPException(400, "attachment is not valid base64")
        receipt_id = store_receipt(body.attachment.media_type, body.attachment.data)
    cid = body.conversation_id or uuid.uuid4().hex
    if cid not in conversations and len(conversations) >= MAX_CONVERSATIONS:
        conversations.pop(next(iter(conversations)))
    messages = conversations.setdefault(cid, [])

    from ddtrace import tracer
    root_span = tracer.current_root_span()  # captured here, in the request's own context, for the AI Guard tags

    async def stream():
        yield f"data: {json.dumps({'type': 'conversation', 'id': cid})}\n\n"
        async for event in run_turn(cid, messages, body.message[:8000], body.prompt_version, engine, receipt_id,
                                    root_span=root_span):
            yield f"data: {json.dumps(event, default=str)}\n\n"
        yield "data: {\"type\": \"done\"}\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
