"""Stand-in for Twilio and scripts/twilio_bridge.py together, to rehearse live calls without ringing anyone.

    uv run uvicorn scripts.fake_twilio:app --port 8010
    # .env or shell: RECOURSE_TWILIO=1 TWILIO_API_BASE=http://127.0.0.1:8010 TWILIO_PUBLIC_URL=https://fake
    #   TWILIO_ACCOUNT_SID=ACfake TWILIO_AUTH_TOKEN=fake TWILIO_FROM_NUMBER=+447700900000
    #   SUPPLIER_PHONE=+447700900001 HAULIER_PHONE=+447700900002
    # FAKE_NO_ANSWER=haulier makes that party not pick up, to see the fallback to scripted answers.

Each call plays the bridge's script: greeting, identity check, one question, goodbye, at a speaking pace.
"""
from __future__ import annotations

import asyncio
import json
import os
import time
import uuid
from urllib.parse import parse_qs

from fastapi import FastAPI, Request
from fastapi.responses import StreamingResponse

app = FastAPI()
EVENTS: list[dict] = []
SUBS: set[asyncio.Queue] = set()
CALLS: dict[str, str] = {}

SCRIPT = {
    "supplier": ("Rasal", "incident", "Did anything unusual happen at your plant in May, like a process upset?",
                 "Yes, we had an acetylene converter upset at Rafnes in early May.", True),
    "haulier": ("Shihao", "seals", "Were the seals on the tank car intact when it arrived?",
                "Yes, the seals were intact and the numbers matched.", True),
}


def emit(kind: str, role: str, **data) -> None:
    ev = {"kind": kind, "role": role, "at": time.time(), **data}
    EVENTS.append(ev)
    for q in list(SUBS):
        q.put_nowait(ev)


async def play(call_sid: str, role: str) -> None:
    if os.environ.get("FAKE_NO_ANSWER") == role:
        CALLS[call_sid] = "ringing"
        await asyncio.sleep(6)
        CALLS[call_sid] = "no-answer"
        return
    name, qid, question, answer, confirms = SCRIPT[role]
    CALLS[call_sid] = "ringing"
    await asyncio.sleep(3)
    CALLS[call_sid] = "in-progress"
    emit("call_connected", role)
    steps = [
        ("agent_said", "Hello, this is an AI agent calling on behalf of Norvane Chemicals. This call is recorded. "
                       "Could you tell me your name?"),
        ("person_said", f"It's {name}."),
        ("identity", name),
        ("agent_said", f"Thank you, {name}. {question}"),
        ("person_said", answer),
        ("answer", answer),
        ("agent_said", "Thank you. A colleague will follow up in writing today. Goodbye."),
    ]
    for kind, text in steps:
        await asyncio.sleep(2.5)
        if kind == "identity":
            emit("identity", role, said=text, verified=True, attempt=1)
        elif kind == "answer":
            emit("answer", role, question_id=qid, answer=text, confirms=confirms)
        else:
            emit(kind, role, text=text)
    await asyncio.sleep(1.5)
    emit("call_ended", role)
    CALLS[call_sid] = "completed"


@app.get("/results")
async def results() -> dict:
    return {"results": {}, "decision": {}}


@app.get("/events")
async def events(request: Request):
    q: asyncio.Queue = asyncio.Queue()
    SUBS.add(q)

    async def stream():
        try:
            for ev in EVENTS[-200:]:
                yield f"data: {json.dumps(ev)}\n\n"
            while not await request.is_disconnected():
                try:
                    yield f"data: {json.dumps(await asyncio.wait_for(q.get(), 15))}\n\n"
                except asyncio.TimeoutError:
                    yield ": keep-alive\n\n"
        finally:
            SUBS.discard(q)

    return StreamingResponse(stream(), media_type="text/event-stream")


@app.post("/2010-04-01/Accounts/{account}/Calls.json")
async def dial(account: str, request: Request) -> dict:
    form = parse_qs((await request.body()).decode())  # Twilio's form encoding, without needing python-multipart
    role = form.get("Url", [""])[0].split("role=")[-1]
    call_sid = "CA" + uuid.uuid4().hex[:16]
    CALLS[call_sid] = "queued"
    asyncio.create_task(play(call_sid, role))
    return {"sid": call_sid, "status": "queued"}


@app.get("/2010-04-01/Accounts/{account}/Calls/{call_sid}.json")
async def status(account: str, call_sid: str) -> dict:
    return {"sid": call_sid, "status": CALLS.get(call_sid, "failed")}


@app.post("/2010-04-01/Accounts/{account}/Calls/{call_sid}.json")
async def hang_up(account: str, call_sid: str) -> dict:
    CALLS[call_sid] = "completed"
    return {"sid": call_sid, "status": "completed"}
