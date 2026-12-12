"""Twilio phone calls <-> PolyAI Dialog-RSN-1 voice, with a role per call and a decision from the answers.

Twilio rings each number, then streams the call audio (8 kHz mu-law) to /twilio/media over a WebSocket.
We convert it to PCM16 16 kHz for PolyAI, and PolyAI's PCM16 24 kHz voice back to 8 kHz mu-law for Twilio.
Each call has a role (supplier, haulier, or test). PolyAI asks that role's questions and records each
answer with the record_answer tool; GET /results returns the answers and the decision.

Run:
    .venv/bin/uvicorn scripts.twilio_bridge:app --port 8010
    cloudflared tunnel --url http://localhost:8010
    .venv/bin/python scripts/parallel_case.py https://<tunnel-host>

Every call has a hard Twilio TimeLimit (default 90 s) so a test can't run up cost.
"""
from __future__ import annotations

import asyncio
import audioop  # stdlib on 3.12 (removed in 3.13); enough for mu-law and resampling
import base64
import difflib
import json
import os
import re
import sys
import time
import warnings
from pathlib import Path

import numpy as np
from fastapi import FastAPI, Request, WebSocket
from fastapi.responses import Response

warnings.filterwarnings("ignore", category=DeprecationWarning)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from recourse.channels.polyai_realtime import PolySession  # noqa: E402
from recourse.config import get_settings  # noqa: E402

settings = get_settings()
app = FastAPI()

OPENING = "Hello, this is an AI agent calling on behalf of Norvane Chemicals. This call is recorded."

# Scenario: delivery DL-809080 reached a customer off-colour. Before discussing anything, the agent checks it is
# speaking to the named contact, then asks each party ONE question. Answers from unverified people are not used.
ROLES: dict[str, dict] = {
    "test": {"party": "a test contact", "expected": "", "purpose": "a short test call",
             "questions": [("hear", "Can you hear me clearly?")]},
    "supplier": {
        "party": "Halvard Olefins, the ethylene supplier", "expected": os.environ.get("SUPPLIER_NAME", "Rasal"),
        "purpose": "a delivery made with your ethylene reached a customer off-colour",
        "questions": [("incident", "Did anything unusual happen at your plant in May, like a process upset?")],
    },
    "haulier": {
        "party": "Ferrovia Chem Rail, the rail haulier", "expected": os.environ.get("HAULIER_NAME", "Shihao"),
        "purpose": "a delivery you carried for us, D L 8 0 9 0 8 0, arrived off-colour",
        "questions": [("seals", "Were the seals on the tank car intact when it arrived?")],
    },
}

TOOLS = [
    {"type": "function", "name": "verify_identity",
     "description": "Check the name the person gave. Call it as soon as they say their name, then follow the reply exactly.",
     "parameters": {"type": "object", "properties": {"name": {"type": "string", "description": "the name they said"}},
                    "required": ["name"]}},
    {"type": "function", "name": "record_answer",
     "description": "Record the person's answer to a question. Call it right after they answer.",
     "parameters": {"type": "object", "properties": {
         "question_id": {"type": "string", "description": "id of the question that was answered"},
         "answer": {"type": "string", "description": "their answer in one plain sentence"},
         "confirms": {"type": "boolean", "description": "true if they said yes to the question, false if they said no"},
     }, "required": ["question_id", "answer", "confirms"]}},
]

RESULTS: dict[str, dict] = {}  # role -> {"answers": {...}, "identity": {...}, "started": t, "ended": t}


def _norm(s: str) -> str:
    return re.sub(r"[^a-z]", "", (s or "").lower())


ALIASES = {"rasal": ["russell", "rasel", "rassel", "rizal", "rachel", "russel", "rosal", "salam", "amrsalam",
                     "imrasal", "rasul", "rassal", "razal", "rozal", "basal"],
           "shihao": ["shehao", "shehow", "shihow", "xihao", "chihao", "shiyao", "sheehow", "shihaw", "shehaw", "shao"]}


def name_matches(said: str, expected: str) -> bool:
    """Known mishearings, adjacent words joined ("She how" -> "shehow"), then a loose spelling match."""
    if not expected:
        return True
    exp = _norm(expected)
    words = [w for w in re.split(r"\s+", said or "") if w]
    cands = {_norm(said)} | {_norm(w) for w in words} | {_norm(a + b) for a, b in zip(words, words[1:])}
    ok = {exp, *ALIASES.get(exp, [])}
    return any(c in ok or difflib.SequenceMatcher(None, c, exp).ratio() >= 0.7 for c in cands if c)


def _old_name_matches(said: str, expected: str) -> bool:
    """Phone transcription mangles names ("Rasal" -> "Russell"), so compare loosely, word by word."""
    if not expected:
        return True
    exp = _norm(expected)
    return any(difflib.SequenceMatcher(None, _norm(w), exp).ratio() >= 0.6 for w in re.split(r"\s+", said or "") if w)


def instructions(role: str) -> str:
    r = ROLES[role]
    qs = "\n".join(f"- {qid}: {text}" for qid, text in r["questions"])
    verify = ("Then ask: 'Before I go on, could you tell me your name?' When they answer, call verify_identity with "
              "the name, and do exactly what its reply says.\n") if r["expected"] else ""
    return (
        f"You are an AI agent on a phone call for the quality team at Norvane Chemicals, speaking to {r['party']}.\n"
        f"Your first words must be exactly: \"{OPENING}\"\n{verify}"
        f"Once you may continue, say in one short sentence why you are calling: {r['purpose']}. "
        f"Then ask this, and wait for the answer:\n{qs}\n"
        "After the answer, call record_answer with the question id, the answer, and confirms true for yes or false "
        "for no. Then thank them, say goodbye, and stop talking. Keep every turn to one short sentence. "
        "Never say who is at fault, never discuss money, and never mention the name you expect."
    )


def decide() -> dict:
    """Rules over answers from VERIFIED people only: who is at fault, what happens next, who must approve."""
    def usable(role: str) -> dict:
        r = RESULTS.get(role, {})
        return r.get("answers", {}) if r.get("identity", {}).get("verified") else {}

    def yes(answers: dict, qid: str):
        a = answers.get(qid)
        return None if a is None else bool(a.get("confirms"))

    sup, hau = usable("supplier"), usable("haulier")
    incident, seals = yes(sup, "incident"), yes(hau, "seals")
    identity = []
    for role in ("supplier", "haulier"):
        idn = RESULTS.get(role, {}).get("identity")
        if idn is None:
            identity.append(f"{role}: identity not checked (no answer)")
        else:
            ok = "verified" if idn["verified"] else "NOT verified, answers ignored"
            identity.append(f"{role}: said '{idn['said']}', expected {idn['expected']} -> {ok}")
    why, actions = [], []
    if incident is not None:
        why.append(f"Supplier: process upset in May: {'yes' if incident else 'no'} ({sup['incident']['answer']})")
    if seals is not None:
        why.append(f"Haulier: seals intact on arrival: {'yes' if seals else 'no'} ({hau['seals']['answer']})")

    if incident is None and seals is None:
        finding = "No usable evidence yet: nobody verified answered."
        actions = ["Retry both parties by email", "Escalate to the quality lead"]
    elif incident and seals is not False:
        finding = ("Supplier: Halvard confirmed an upset and the seals were intact, so transport is cleared."
                   if seals else "Likely supplier: Halvard confirmed an upset; transport not yet confirmed.")
        actions = ["Prepare (do not send) a recovery claim against Halvard Olefins",
                   "Open a supplier corrective action request (8D)"]
    elif incident and seals is False:
        finding = "Shared: the supplier confirmed an upset and the seals were broken."
        actions = ["Prepare claims against both, pending a lab retest of retained samples"]
    elif seals is False:
        finding = "Haulier: the seals were broken and the supplier reports no upset."
        actions = ["Prepare a transport claim against Ferrovia Chem Rail", "Request seal and cleaning records"]
    else:
        finding = "Not proven: no upset reported and the seals were intact."
        actions = ["Do not claim: retest retained samples and request certificates"]
    return {"finding": finding, "identity": identity, "evidence": why, "actions": actions,
            "approval": "Required: a person approves in Slack before anything leaves Norvane."}


EVENTS: list[dict] = []                     # every call event, in order (for late joiners)
_SUBSCRIBERS: set[asyncio.Queue] = set()


def emit(kind: str, role: str, **data) -> None:
    """Push one live call event to every dashboard listening on GET /events (Server-Sent Events)."""
    ev = {"kind": kind, "role": role, "party": ROLES.get(role, {}).get("party", role), "at": time.time(), **data}
    EVENTS.append(ev)
    for q in list(_SUBSCRIBERS):
        q.put_nowait(ev)


@app.get("/events")
async def events(request: Request):
    """Live call feed for the dashboard: one JSON event per line, as Server-Sent Events.
    Kinds: call_connected, agent_said, person_said, identity, answer, call_ended, decision."""
    from fastapi.responses import StreamingResponse

    q: asyncio.Queue = asyncio.Queue()
    _SUBSCRIBERS.add(q)

    async def stream():
        try:
            for ev in EVENTS[-200:]:
                yield f"data: {json.dumps(ev)}\n\n"
            while not await request.is_disconnected():
                try:
                    ev = await asyncio.wait_for(q.get(), 15)
                    yield f"data: {json.dumps(ev)}\n\n"
                except asyncio.TimeoutError:
                    yield ": keep-alive\n\n"
        finally:
            _SUBSCRIBERS.discard(q)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "Access-Control-Allow-Origin": "*"})


EXPECTED: set[str] = set()   # roles dialled by the current /start
ENDED: set[str] = set()
TWILIO_FINAL = {"completed", "busy", "failed", "no-answer", "canceled"}


def _mark_ended(role: str, status: str = "completed") -> None:
    if role in ENDED:
        return
    ENDED.add(role)
    emit("call_ended", role, status=status)
    if EXPECTED and EXPECTED <= ENDED:
        emit("all_done", "case", **decide())


@app.post("/start")
async def start(request: Request) -> dict:
    """Ring the supplier and the haulier at the same time. Body (optional): {"roles": ["supplier", "haulier"]}.
    Needs BRIDGE_PUBLIC_URL (the tunnel) and the Twilio + phone settings in .env. Returns at once; follow /events."""
    import httpx

    body = {}
    try:
        body = await request.json()
    except Exception:  # noqa: BLE001
        pass
    roles = [r for r in body.get("roles", ["supplier", "haulier"]) if r in ROLES and r != "test"]
    base = os.environ.get("BRIDGE_PUBLIC_URL", "").rstrip("/")
    sid, token, from_ = (os.environ.get(k, "") for k in ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_FROM_NUMBER"))
    phones = {"supplier": os.environ.get("SUPPLIER_PHONE", ""), "haulier": os.environ.get("HAULIER_PHONE", "")}
    missing = [k for k, v in {"BRIDGE_PUBLIC_URL": base, "TWILIO_ACCOUNT_SID": sid, "TWILIO_AUTH_TOKEN": token,
                              "TWILIO_FROM_NUMBER": from_}.items() if not v] + [f"{r.upper()}_PHONE" for r in roles if not phones.get(r)]
    if missing:
        return {"ok": False, "error": f"missing settings: {', '.join(missing)}"}
    RESULTS.clear(); EVENTS.clear(); EXPECTED.clear(); ENDED.clear()
    limit = os.environ.get("TWILIO_TIME_LIMIT_S", "90")
    api = f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Calls.json"
    placed = {}
    async with httpx.AsyncClient(auth=(sid, token), timeout=15) as http:
        for role in roles:
            r = await http.post(api, data={"To": phones[role], "From": from_, "Url": f"{base}/twilio/voice?role={role}",
                                           "Method": "POST", "TimeLimit": limit,
                                           "StatusCallback": f"{base}/twilio/status?role={role}",
                                           "StatusCallbackMethod": "POST"})
            if r.status_code >= 400:
                emit("call_failed", role, error=str(r.json().get("message")))
                continue
            EXPECTED.add(role)
            placed[role] = r.json()["sid"]
            emit("dialing", role, number_tail=phones[role][-3:])
    return {"ok": bool(placed), "calls": placed, "limit_s": int(limit)}


@app.post("/twilio/status")
async def twilio_status(request: Request) -> Response:
    """Twilio's call-status callback: ends a party that never picked up (busy, no-answer, failed)."""
    role = request.query_params.get("role", "")
    form = await request.form()
    status = str(form.get("CallStatus", ""))
    if role in EXPECTED and status in TWILIO_FINAL:
        _mark_ended(role, status)
    return Response(status_code=204)


@app.get("/results")
async def results() -> dict:
    return {"results": RESULTS, "decision": decide()}


@app.post("/reset")
async def reset() -> dict:
    RESULTS.clear()
    return {"ok": True}


@app.post("/twilio/voice")
async def voice(request: Request) -> Response:
    host = request.headers.get("host", "")
    role = request.query_params.get("role", "test")
    role = role if role in ROLES else "test"
    twiml = (f'<?xml version="1.0" encoding="UTF-8"?><Response><Connect>'
             f'<Stream url="wss://{host}/twilio/media"><Parameter name="role" value="{role}"/></Stream>'
             f'</Connect></Response>')
    return Response(content=twiml, media_type="application/xml")


@app.websocket("/twilio/media")
async def media(ws: WebSocket) -> None:
    await ws.accept()
    # Wait for Twilio's start event: it carries the stream id and our role parameter.
    while True:
        msg = json.loads(await ws.receive_text())
        if msg.get("event") == "start":
            break
    stream_sid = msg["start"]["streamSid"]
    role = msg["start"].get("customParameters", {}).get("role", "test")
    role = role if role in ROLES else "test"
    record = RESULTS.setdefault(role, {"answers": {}})
    record["started"] = time.time()
    print(f"[{role}] call connected, stream {stream_sid}", flush=True)
    emit("call_connected", role)
    in_state = None
    out_left = b""          # PCM16 24 kHz bytes not yet decimated (need groups of 3 samples)
    speaking_until = 0.0    # wall-clock time when the agent's audio already sent to Twilio finishes playing
    extra = {"audio": {"input": {"format": {"type": "audio/pcm", "rate": 16000},
                                 "turn_detection": {"type": "server_vad", "create_response": True}}}}

    async def on_tool(name: str, args: dict) -> str:
        if name == "verify_identity":
            said, expected = str(args.get("name", "")), ROLES[role]["expected"]
            ok = name_matches(said, expected)
            tries = record.get("identity", {}).get("tries", 0) + 1
            record["identity"] = {"said": said, "expected": expected, "verified": ok, "tries": tries}
            print(f"[{role}] IDENTITY try {tries} said={said!r} expected={expected!r} -> {'VERIFIED' if ok else 'NOT VERIFIED'}", flush=True)
            emit("identity", role, said=said, verified=ok, attempt=tries)
            if ok:
                return '{"verified": true, "next": "Thank them and continue with why you are calling."}'
            if tries == 1:
                return ('{"verified": false, "next": "Say sorry, the line is unclear, and ask them to say just their '
                        'first name once more, slowly. Then call verify_identity again."}')
            return ('{"verified": false, "next": "Say you can only discuss this with the named contact, that a colleague '
                    'will follow up in writing, say goodbye, and stop. Ask no questions."}')
        if name == "record_answer":
            qid = str(args.get("question_id", ""))
            record["answers"][qid] = {"answer": str(args.get("answer", "")), "confirms": args.get("confirms")}
            print(f"[{role}] ANSWER {qid}: {args.get('answer')} (confirms={args.get('confirms')})", flush=True)
            emit("answer", role, question_id=qid, answer=str(args.get('answer', '')), confirms=args.get('confirms'))
            return '{"ok": true}'
        return '{"error": "unknown tool"}'

    async with PolySession(settings.poly_realtime_url, settings.poly_api_key, instructions(role), TOOLS, on_tool,
                           modalities=("audio",), session_extra=extra, timeout_s=120) as poly:
        await poly.add_user_text("(The call has connected. Greet the person and begin.)")
        await poly.send({"type": "response.create"})

        async def twilio_to_poly() -> None:
            nonlocal in_state
            while True:
                m = json.loads(await ws.receive_text())
                ev = m.get("event")
                if ev == "media":
                    # Half-duplex: while the agent's voice is still playing on the phone, don't feed the caller's
                    # line to PolyAI. Line noise and echo otherwise cut the agent off mid-sentence.
                    if time.time() < speaking_until + 0.3:
                        continue
                    pcm8 = audioop.ulaw2lin(base64.b64decode(m["media"]["payload"]), 2)
                    pcm16, in_state = audioop.ratecv(pcm8, 2, 1, 8000, 16000, in_state)
                    await poly.send({"type": "input_audio_buffer.append", "audio": base64.b64encode(pcm16).decode()})
                elif ev == "stop":
                    print(f"[{role}] call ended", flush=True)
                    _mark_ended(role)
                    return

        async def poly_to_twilio() -> None:
            nonlocal out_left, speaking_until
            words: list[str] = []
            while True:
                ev = json.loads(await poly.ws.recv())
                t = ev.get("type", "")
                if t == "response.output_audio.delta":
                    # 24 kHz -> 8 kHz by averaging each group of 3 samples (a simple low-pass, so no metallic aliasing).
                    raw = out_left + base64.b64decode(ev.get("delta", ""))
                    samples = np.frombuffer(raw[: len(raw) // 2 * 2], dtype=np.int16)
                    n = len(samples) // 3 * 3
                    out_left = samples[n:].tobytes() + raw[len(raw) // 2 * 2:]
                    if n == 0:
                        continue
                    pcm8 = samples[:n].reshape(-1, 3).mean(axis=1).astype(np.int16).tobytes()
                    ulaw = audioop.lin2ulaw(pcm8, 2)
                    # Send in 20 ms frames (160 bytes at 8 kHz mu-law), the size Twilio plays smoothly.
                    for i in range(0, len(ulaw), 160):
                        payload = base64.b64encode(ulaw[i:i + 160]).decode()
                        await ws.send_text(json.dumps({"event": "media", "streamSid": stream_sid, "media": {"payload": payload}}))
                    speaking_until = max(speaking_until, time.time()) + len(ulaw) / 8000
                elif t == "response.output_audio_transcript.delta":
                    words.append(ev.get("delta", ""))
                elif t == "response.function_call_arguments.done":
                    await poly._tool(ev)
                    await poly.send({"type": "response.create"})
                elif t == "response.done" and words:
                    print(f"[{role}] agent: {''.join(words).strip()}", flush=True)
                    emit("agent_said", role, text=''.join(words).strip())
                    words.clear()
                elif t.endswith("input_audio_transcription.completed") and ev.get("transcript"):
                    print(f"[{role}] person: {ev['transcript'].strip()}", flush=True)
                    emit("person_said", role, text=ev['transcript'].strip())
                elif t == "error":
                    print(f"[{role}] poly error: {ev.get('error', {}).get('message')}", flush=True)

        a, b = asyncio.create_task(twilio_to_poly()), asyncio.create_task(poly_to_twilio())
        done, pending = await asyncio.wait({a, b}, return_when=asyncio.FIRST_COMPLETED)
        for task in pending:
            task.cancel()
        for task in done:
            if task.exception():
                print(f"[{role}] bridge stopped: {task.exception()!r}", flush=True)
    record["ended"] = time.time()
