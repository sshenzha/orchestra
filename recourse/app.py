"""FastAPI app: start a case, stream it to the dashboard (SSE), approve it.

    uvicorn recourse.app:app --reload --port 8000     then open http://localhost:8000
"""
from __future__ import annotations

import asyncio
import json
import re
import secrets
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel

from .calls import mask
from .case_runner import CaseRunner
from .config import ROOT, get_settings
from .graph import connect
from .narrowing import classify

STATIC = ROOT / "recourse" / "static"
state: dict = {}


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    graph = connect(settings)
    runner = CaseRunner(settings, graph)
    state.update(settings=settings, runner=runner, graph=graph)
    slack_task = None
    if settings.has_slack:
        try:
            from .slack_bot import SlackBot

            bot = SlackBot(settings, runner)
            runner.notifier = bot
            slack_task = asyncio.create_task(bot.start())
        except Exception as exc:  # noqa: BLE001
            print(f"[slack] not started: {exc}")
    print(f"[recourse] graph={'live TuringDB' if getattr(graph, 'live', False) else 'fixture'} "
          f"claude={settings.has_claude} polyai={settings.has_poly} slack={settings.has_slack} "
          f"voice_party={settings.voice_party} phone={settings.has_phone} phones={sorted(settings.phones)}"
          + (" DRY RUN" if settings.phone_dry_run else ""))
    if not settings.webhook_key:
        print("[recourse] RECOURSE_WEBHOOK_KEY is not set: /api/polyai/* accepts any caller. Set it before opening a tunnel.")
    yield
    if slack_task:
        slack_task.cancel()


app = FastAPI(title="Recourse", lifespan=lifespan)


class StartCase(BaseModel):
    complaint: str = ""  # empty: the default complaint from settings
    trigger: str = "dashboard"


class Decision(BaseModel):
    decision: str = "approve"  # approve | reject
    by: str = "dashboard"
    note: str = ""


class Note(BaseModel):
    text: str
    by: str = "dashboard"


class PolyComplaint(BaseModel):
    customer: str = ""
    delivery: str = ""
    problem: str = ""
    complaint_code: str = ""
    caller_number: str = ""


class PolyAnswer(BaseModel):
    call_id: str = ""
    number: str = ""
    question_id: str
    answer: str
    confirms: bool | None = None
    evidence_offered: str = ""


class PolyEnd(BaseModel):
    call_id: str = ""
    number: str = ""
    summary: str = ""


def polyai_key(x_recourse_key: str | None = Header(default=None), authorization: str | None = Header(default=None)) -> None:
    """Guards the endpoints a public tunnel exposes. PolyAI's APIs tab sends the key as a header or a Bearer token."""
    key = state["settings"].webhook_key
    given = x_recourse_key or (authorization or "").removeprefix("Bearer ").strip()
    if key and not secrets.compare_digest(given, key):
        raise HTTPException(401, "bad X-Recourse-Key")


def _call(call_id: str, number: str):
    call = state["runner"].calls.find(call_id, number)
    if not call:
        raise HTTPException(404, "no Recourse call is waiting for this call id or number")
    return call


@app.get("/")
async def index():
    return FileResponse(STATIC / "index.html")


@app.get("/api/status")
async def status():
    s = state["settings"]
    return {"graph": "live" if getattr(state["graph"], "live", False) else "fixture", "claude": s.has_claude,
            "polyai": s.has_poly, "slack": s.has_slack, "voice_party": s.voice_party,
            "phone": s.has_phone, "phone_parties": sorted(s.phones), "phone_dry_run": s.phone_dry_run,
            "default_complaint": s.default_complaint, "twilio": s.has_twilio,
            # The one complaint whose supplier and haulier the Twilio bridge can call (docs/live-calls.md).
            "live_call_complaint": "CP-2602"}


@app.get("/api/complaints")
async def complaints():
    """Every complaint the engine can run, with its kind, for the dashboard picker."""
    rows = await asyncio.to_thread(state["graph"].complaints)
    return [{**r, "category": classify(r["text"])[1]} for r in rows]


@app.get("/api/cases/latest")
async def latest_case():
    return {"id": state["runner"].latest}


@app.post("/api/cases")
async def start_case(body: StartCase):
    code = body.complaint.strip().upper() or state["settings"].default_complaint
    case = state["runner"].start(code, body.trigger)
    return {"id": case.id}


@app.get("/api/cases/{case_id}/events")
async def events(case_id: str):
    case = state["runner"].cases.get(case_id)
    if not case:
        raise HTTPException(404, "no such case")

    async def gen():
        async for ev in case.events.stream():
            yield f"data: {json.dumps(ev, default=str)}\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


@app.get("/api/cases")
async def list_cases():
    """Every case in memory, newest first, with the facts the case list and the task board need."""
    timeout = state["settings"].approval_timeout_s
    return [case_facts(c, timeout) for c in reversed(state["runner"].cases.values())]


@app.post("/api/cases/{case_id}/decision")
async def decide(case_id: str, body: Decision):
    runner = state["runner"]
    case = runner.cases.get(case_id)
    if not case or not case.decision or case.decision.done():
        raise HTTPException(409, "nothing is waiting for approval on this case")
    if body.note.strip():
        case.events.emit("note_added", by=body.by, text=body.note.strip()[:1000])
    runner.approve(case_id, body.decision, body.by)
    return {"ok": True}


@app.post("/api/cases/{case_id}/note")
async def add_note(case_id: str, body: Note):
    """Details an approver adds to a case without deciding yet; kept in the case log."""
    case = state["runner"].cases.get(case_id)
    if not case:
        raise HTTPException(404, "no such case")
    if not body.text.strip():
        raise HTTPException(422, "empty note")
    case.events.emit("note_added", by=body.by, text=body.text.strip()[:1000])
    return {"ok": True}


def case_facts(case, approval_timeout_s: float) -> dict:
    """Read a case's own event log into one row: what was found, what is waiting, and on whom."""
    f = {"id": case.id, "code": case.complaint_code, "trigger": case.trigger, "status": case.status,
         "started_at": None, "title": "", "category": "", "stage": "trace", "lead": None, "claim": None,
         "approval": None, "decision": None, "calls": 0, "cleared": 0, "tickets": [], "notices": 0,
         "notes": [], "closing": "", "error": "", "approval_timeout_s": approval_timeout_s,
         "finding": "", "action": "", "follow_ups": []}
    customers = 0
    for ev in list(case.events.history):
        kind = ev["kind"]
        if kind == "case_started":
            f["started_at"] = ev["at"]
        elif kind == "classified":
            f["category"] = ev.get("label", "")
        elif kind == "trace_hop" and ev.get("label") == "Complaint" and not f["title"]:
            f["title"] = ev.get("detail", "")
        elif kind == "radius":
            customers = next((int(str(s["value"]).replace(",", "")) for s in ev.get("stats") or []
                              if str(s.get("label", "")).lower() in ("customer", "customers")
                              and str(s.get("value", "")).replace(",", "").isdigit()), 0)
        elif kind == "suspects":
            ss = ev.get("suspects") or []
            called = [s for s in ss if s["decision"] in ("contact", "contain")]
            hauliers = re.search(r"(\d+) other hauliers", ev.get("message") or "")
            f["calls"] = len(called)
            f["cleared"] = (sum(s["decision"] == "cleared" for s in ss) + (int(hauliers.group(1)) if hauliers else 0)
                            + max(customers - sum(s["role"] == "customer" for s in called), 0))
            f["tickets"] = [s["name"] for s in ss if s["decision"] == "ticket"]
            f["stage"] = "narrow"
        elif kind == "call_started":
            f["stage"] = "call"
        elif kind == "scores":
            ranked = sorted((s for s in ev.get("scores") or [] if s["party_sid"] != "unknown"), key=lambda s: -s["share"])
            if ranked and ranked[0]["share"] > 0:
                f["lead"] = {k: ranked[0][k] for k in ("party_name", "share", "confidence")}
            f["stage"] = "score"
        elif kind == "claim_drafted":
            f["claim"] = {k: ev["claim"].get(k) for k in ("counterparty", "amount_eur", "deadline", "uncovered_eur", "status")}
        elif kind == "notices_drafted":
            f["notices"] = len(ev.get("notices") or [])
        elif kind == "approval_requested":
            f["approval"] = {"items": ev.get("items") or [], "approver": ev.get("approver", ""),
                             "department": "Quality", "requested_at": ev["at"]}
            f["stage"] = "approve"
        elif kind == "follow_ups":
            f["follow_ups"] = ev.get("tasks") or []
        elif kind == "decision_made":
            f["finding"], f["action"] = ev.get("finding", ""), ev.get("action", "")
        elif kind == "note_added":
            f["notes"].append({"by": ev.get("by", ""), "text": ev.get("text", ""), "at": ev["at"]})
        elif kind == "approval_decided":
            f["decision"] = {"decision": ev.get("decision"), "by": ev.get("by"), "at": ev["at"]}
        elif kind == "case_closed":
            f["closing"] = ev.get("message", "")
            f["stage"] = "done"
            if f["claim"] and (ev.get("result") or {}).get("claim"):
                f["claim"]["status"] = ev["result"]["claim"].get("status")
        elif kind == "case_error":
            f["error"] = ev.get("message", "")
    if f["approval"] and not f["decision"] and case.status == "running":
        f["status"] = "waiting"
    elif f["error"]:
        f["status"] = "error"
    return f


# ---------- called by PolyAI's hosted agents (polyai/README.md) ----------

@app.post("/api/polyai/complaint", dependencies=[Depends(polyai_key)])
async def polyai_complaint(body: PolyComplaint):
    """The inbound agent heard a complaint: open a case. The reply is read out to the caller."""
    runner = state["runner"]
    code = await runner.resolve_complaint(body.complaint_code, body.delivery, body.customer, body.problem)
    who = body.customer or "an unnamed caller"
    case = runner.start(code, trigger=f"phone call from {who}", trigger_text=body.problem)
    return {"case_id": case.id, "complaint": code,
            "say": "Thank you. I have logged your complaint and our quality team has started tracing the delivery. "
                   "Please keep the remaining product to one side. We will contact you today."}


@app.get("/api/polyai/brief", dependencies=[Depends(polyai_key)])
async def polyai_brief(call_id: str = "", number: str = ""):
    return _call(call_id, number).brief()


@app.post("/api/polyai/answer", dependencies=[Depends(polyai_key)])
async def polyai_answer(body: PolyAnswer):
    call = _call(body.call_id, body.number)
    call.record(body.question_id, body.answer, body.confirms, body.evidence_offered)
    return {"ok": True, "remaining": call.remaining()}


@app.post("/api/polyai/end", dependencies=[Depends(polyai_key)])
async def polyai_end(body: PolyEnd):
    _call(body.call_id, body.number).finish(body.summary)
    return {"ok": True}


@app.get("/api/polyai/calls", dependencies=[Depends(polyai_key)])
async def polyai_calls():
    """Open calls, for scripts/fake_polyai.py and for checking from a terminal."""
    rehearsal = state["settings"].phone_dry_run  # the harness answers with the engine's own scripts, never on real calls
    return [{"call_id": c.id, "case_id": c.case_id, "party": c.party.sid, "party_name": c.party.name,
             "number": mask(c.number), "remaining": c.remaining(),
             **({"scripted_answers": c.party.scripted_answers} if rehearsal else {})}
            for c in state["runner"].calls.open_calls()]
