"""FastAPI app: start a case, stream it to the dashboard (SSE), approve it.

    uvicorn recourse.app:app --reload --port 8000     then open http://localhost:8000
"""
from __future__ import annotations

import asyncio
import json
import re
import secrets
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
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
    return FileResponse(STATIC / "app.html")


@app.get("/icons/{name}")
async def icon(name: str):
    path = STATIC / "icons" / re.sub(r"[^a-z0-9_.-]", "", name)
    if not path.is_file():
        raise HTTPException(404, "no such icon")
    return FileResponse(path)


@app.get("/classic")
async def classic():
    """The previous dashboard, kept while the new one settles."""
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


class Ask(BaseModel):
    question: str
    history: list[dict] = []
    by: str = "dashboard"


REPLY_SCHEMA = {"type": "object", "properties": {
    "answer": {"type": "string", "description": "A direct answer in one to three plain sentences, no em dashes."},
    "points": {"type": "array", "items": {"type": "string"}, "description": "Up to five short supporting points, each one line. Cite evidence ids like [G2] when used."},
    "actions": {"type": "array", "items": {"type": "object", "properties": {
        "label": {"type": "string", "description": "Button text, under five words, e.g. Open CP-2602"},
        "kind": {"type": "string", "enum": ["open_case", "open_inbox", "open_supplier"]},
        "case_code": {"type": "string"}, "tab": {"type": "string", "enum": ["overview", "agent", "evidence", "comms", "workflow"]},
        "supplier": {"type": "string", "description": "Exact supplier or party name"}}, "required": ["label", "kind"]},
        "description": "Up to three next steps the user can click."}},
    "required": ["answer"]}


async def _agent_reply(system: str, history: list[dict], q: str) -> dict | None:
    """A structured reply: a short answer, supporting points, and actions the dashboard turns into buttons."""
    llm = state["runner"].llm
    if not llm.available:
        return None
    convo = "\n".join(f"{m['role'].upper()}: {m['content']}" for m in history[-8:] if m.get("role") in ("user", "assistant") and m.get("content"))
    out = await llm.structured(system, (f"Earlier in this conversation:\n{convo}\n\n" if convo else "") + f"QUESTION: {q}", "reply", REPLY_SCHEMA, max_tokens=1200)
    if not out or not out.get("answer"):
        return None
    ids = {}
    for c in state["runner"].cases.values():
        ids[c.complaint_code] = c.id
    acts = []
    for a in (out.get("actions") or [])[:3]:
        if a.get("kind") == "open_case" and ids.get(a.get("case_code", "")):
            acts.append({**a, "case_id": ids[a["case_code"]]})
        elif a.get("kind") in ("open_inbox", "open_supplier"):
            acts.append(a)
    return {"answer": out["answer"], "points": [p for p in (out.get("points") or [])][:5], "actions": acts}


def _case_record(case) -> str:
    """The case's own log, condensed, as the only source the agent may answer from."""
    keep = []
    for ev in list(case.events.history):
        k = ev["kind"]
        if k == "turn":
            continue
        if k == "suspects":
            for s in ev.get("suspects", []):
                keep.append(f"SUSPECT {s.get('name')} ({s.get('role')}): decision={s.get('decision')}, prior={s.get('prior')}, reason={s.get('reason')}")
                for e in s.get("evidence", []):
                    keep.append(f"  EVIDENCE {e.get('id')}: {e.get('summary')}")
            continue
        if k == "scores":
            for s in ev.get("scores", []):
                keep.append(f"SCORE {s.get('party_name')}: share={s.get('share')}, confidence={s.get('confidence')}, evidence={s.get('evidence_ids')}, why={s.get('rationale')}")
            continue
        if k == "answer":
            keep.append(f"ANSWER from {ev.get('party_name')} [{ev.get('question_id')}]: {ev.get('answer')}")
            continue
        if k == "claim_drafted":
            c = ev.get("claim", {})
            keep.append(f"CLAIM against {c.get('counterparty')}: EUR {c.get('amount_eur')}, basis={c.get('basis')}, deadline={c.get('deadline')}, cap={c.get('cap_eur')}, above cap={c.get('uncovered_eur')}")
            continue
        msg = ev.get("message") or ev.get("summary") or ev.get("detail") or ev.get("finding") or ""
        keep.append(f"{k.upper()}: {msg}" + (f" ({ev.get('label')} {ev.get('code', '')})" if k == "trace_hop" else ""))
    return "\n".join(keep)[-24000:]


@app.post("/api/cases/{case_id}/ask")
async def ask_case(case_id: str, body: Ask):
    """Ask the agent about one case. It answers only from the case record and cites evidence ids."""
    case = state["runner"].cases.get(case_id)
    if not case:
        raise HTTPException(404, "no such case")
    q = body.question.strip()[:1000]
    if not q:
        raise HTTPException(422, "empty question")
    return await _ask(case, q, body.history, body.by)


async def _ask(case, q: str, history: list[dict], by: str) -> str:
    llm = state["runner"].llm
    system = ("You are Recourse, the agent that ran this case. Answer the user's question using only the case record below. "
              "Be short and plain: two to five sentences, no em dashes. Cite evidence ids in brackets like [G2] when you use them. "
              "If the record does not say, say so and suggest who to ask.\n\nCASE RECORD\n" + _case_record(case))
    msgs = [m for m in history[-8:] if m.get("role") in ("user", "assistant") and m.get("content")]
    reply = await _agent_reply(system + "\nThe case code is " + case.complaint_code + ".", msgs, q)
    answer = reply["answer"] if reply else (await llm.text(system, msgs + [{"role": "user", "content": q}], max_tokens=800) if llm.available else None)
    if reply:
        case.events.emit("question_asked", by=by[:80], question=q, answer=answer, message=f"{by[:80]} asked: {q}")
        return reply
    if not answer:
        answer = "The AI layer is not reachable right now. From the record: " + (next((e.get("message", "") for e in reversed(case.events.history) if e["kind"] == "decision_made"), "") or "the case is still running.")
    case.events.emit("question_asked", by=by[:80], question=q, answer=answer, message=f"{by[:80]} asked: {q}")
    return {"answer": answer, "points": [], "actions": []}


def _graph_data():
    """The part of the knowledge graph the agent has walked, across every case, with what each case decided."""
    nodes, edges = {}, set()
    def node(i, label, kind):
        return nodes.setdefault(i, {"id": i, "label": label, "kind": kind, "cases": {}, "detail": ""})
    for case in state["runner"].cases.values():
        hist = list(case.events.history)
        hops = [e for e in hist if e["kind"] == "trace_hop"]
        finding = next((e.get("finding", "") for e in reversed(hist) if e["kind"] == "decision_made"), "")
        category = next((e.get("label", "") for e in hist if e["kind"] == "classified"), "")
        scores = next((e.get("scores", []) for e in reversed(hist) if e["kind"] == "scores"), [])
        prev = None
        for e in hops:
            n = node(e.get("sid") or e.get("code"), f"{e.get('label')} {e.get('code') or ''}".strip(), e.get("label", "Record"))
            n["detail"] = n["detail"] or e.get("detail", "")
            n["cases"][case.complaint_code] = {"role": "on the path", "category": category, "finding": finding}
            if prev: edges.add((prev, n["id"]))
            prev = n["id"]
        root = hops[0].get("sid") if hops else None
        for e in hist:
            if e["kind"] != "suspects":
                continue
            for s in e.get("suspects", []):
                n = node(s["sid"], s["name"], s.get("role", "party"))
                sc = next((x for x in scores if x.get("party_sid") == s["sid"]), None)
                n["cases"][case.complaint_code] = {"role": s.get("decision"), "reason": s.get("reason"), "category": category, "finding": finding,
                                                   "share": sc.get("share") if sc else None, "confidence": sc.get("confidence") if sc else None}
                if root: edges.add((root, n["id"]))
    return nodes, edges


@app.get("/api/brain")
async def brain():
    nodes, edges = _graph_data()
    return {"nodes": list(nodes.values()), "edges": [{"a": a, "b": b} for a, b in edges],
            "graph": "live" if getattr(state["graph"], "live", False) else "fixture"}


@app.post("/api/ask")
async def ask_all(body: Ask):
    """Ask the agent about all cases at once: what needs attention, patterns, who is at fault where."""
    q = body.question.strip()[:1000]
    if not q:
        raise HTTPException(422, "empty question")
    timeout = state["settings"].approval_timeout_s
    rows = [case_facts(c, timeout) for c in reversed(state["runner"].cases.values())][:60]
    brief = [{k: f.get(k) for k in ("id", "code", "title", "category", "status", "finding", "action", "lead", "claim", "approval", "decision", "cleared", "calls")} for f in rows]
    llm = state["runner"].llm
    system = ("You are Recourse, the agent that investigates supply-chain problems for this company. Answer using only the cases below. "
              "Be short and plain: two to six sentences or a short list, no em dashes. Name cases by their code. Say what needs a person first when relevant.\n\nCASES\n"
              + json.dumps(brief, default=str)[:24000])
    msgs = [m for m in body.history[-8:] if m.get("role") in ("user", "assistant") and m.get("content")]
    reply = await _agent_reply(system, msgs, q)
    if reply:
        return reply
    answer = await llm.text(system, msgs + [{"role": "user", "content": q}], max_tokens=800) if llm.available else None
    return {"points": [], "actions": [], "answer": answer or f"The AI layer is not reachable right now. There are {len(rows)} cases; {sum(1 for f in rows if f.get('approval') and not f.get('decision'))} need a person."}


class Note(BaseModel):
    scope: str = "all"
    kind: str


NOTE_ASK = {
    "case_brief": "Where does this case stand, and what should the user do now? Answer in one or two sentences. Points: up to three key facts, citing evidence ids.",
    "recommend": "A person must decide on the pending approval. Start the answer with 'Approve' or 'Reject' as your recommendation, then why, in one sentence. Points: up to three reasons citing evidence ids, including the main risk.",
    "evidence": "Which proof is strongest and which is weakest for the decision? Answer in one sentence. Points: up to three, each naming one proof id and why it matters.",
    "comms": "What did each party say on the calls? Answer in one sentence. Points: one per party, what they confirmed or refused.",
    "trace": "Explain in plain words how you reached the decision, as an expert would to a busy manager. One sentence. Points: up to three turning points.",
    "cases_all": "Summarise all cases for a manager: what needs a person first, and any pattern across suppliers or carriers. One or two sentences. Points: up to three.",
    "jobs": "Looking at the cases, which job or workflow setting would you change, for example the confidence bar or the money limit, and why? One sentence. Points: up to three suggestions.",
}
_NOTES: dict = {}


@app.post("/api/note")
async def agent_note(body: Note):
    """A short structured note from the agent for one page or tab. Cached until the case changes; never written to the case."""
    q = NOTE_ASK.get(body.kind)
    if not q:
        raise HTTPException(422, "unknown note")
    runner = state["runner"]
    if body.scope != "all":
        case = runner.cases.get(body.scope)
        if not case:
            raise HTTPException(404, "no such case")
        key = (body.scope, body.kind, sum(1 for e in case.events.history if e["kind"] in ("scores", "approval_requested", "approval_decided", "claim", "call_ended")))
        system = ("You are Recourse, the agent that ran this case. Use only the case record below. Plain words, no em dashes. "
                  "Cite evidence ids in brackets like [G2].\n\nCASE RECORD\n" + _case_record(case) + "\nThe case code is " + case.complaint_code + ".")
    else:
        timeout = state["settings"].approval_timeout_s
        rows = [case_facts(c, timeout) for c in reversed(runner.cases.values())][:60]
        key = ("all", body.kind, len(rows), sum(1 for f in rows if f.get("decision")))
        brief = [{k: f.get(k) for k in ("id", "code", "title", "category", "status", "finding", "action", "lead", "claim", "approval", "decision", "cleared")} for f in rows]
        system = ("You are Recourse, the agent that investigates supply-chain problems for this company. Use only the cases below. "
                  "Plain words, no em dashes. Name cases by their code.\n\nCASES\n" + json.dumps(brief, default=str)[:24000])
    if key in _NOTES:
        return _NOTES[key]
    try:
        reply = await asyncio.wait_for(_agent_reply(system, [], q), 40)
    except Exception:
        reply = None
    if not reply:
        return {"answer": "The AI layer is not reachable right now. Everything on this page comes from the record.", "points": [], "actions": [], "offline": True}
    _NOTES[key] = reply
    return reply


class Insight(BaseModel):
    id: str


@app.post("/api/brain/insight")
async def brain_insight(body: Insight):
    """The agent's short analysis of one record in the knowledge graph, from every case it appears in."""
    nodes, edges = _graph_data()
    n = nodes.get(body.id)
    if not n:
        raise HTTPException(404, "not in the graph yet")
    linked = [nodes[b if a == body.id else a]["label"] for a, b in edges if body.id in (a, b)]
    facts = json.dumps({"record": n["label"], "kind": n["kind"], "detail": n["detail"], "cases": n["cases"], "connected_to": linked[:30]}, default=str)[:12000]
    llm = state["runner"].llm
    schema = {"type": "object", "properties": {
        "summary": {"type": "string", "description": "One sentence: what this record is and why it matters."},
        "involved": {"type": "array", "items": {"type": "string"}, "description": "Up to three short lines: the cases and links it is part of."},
        "pattern": {"type": "string", "description": "One sentence on any pattern across cases, or that the data is too thin."},
        "action": {"type": "string", "description": "One recommended next step, starting with a verb."},
        "strength": {"type": "string", "enum": ["strong", "moderate", "thin"], "description": "How much evidence the analysis rests on."}},
        "required": ["summary", "pattern", "action", "strength"]}
    out = await llm.structured("You analyse one record in a company's supplier network for a quality or procurement manager. Use only the facts given. Plain short sentences, no em dashes.",
                               facts, "analysis", schema, max_tokens=700) if llm.available else None
    if out and out.get("summary"):
        return {"analysis": out}
    return {"analysis": {"summary": "The AI layer is not reachable right now.", "involved": [], "pattern": "", "action": "Use the facts on the left.", "strength": "thin"}}


MCP_TOOLS = [
    {"name": "list_cases", "description": "List Recourse cases, newest first, with status, finding, party at fault and confidence.",
     "inputSchema": {"type": "object", "properties": {"status": {"type": "string", "enum": ["all", "needs_approval", "working", "filed", "rejected"], "description": "Filter by status"}}}},
    {"name": "list_complaints", "description": "Search the complaints the agent can open a case for.",
     "inputSchema": {"type": "object", "properties": {"query": {"type": "string", "description": "Words in the code, customer or problem"}}}},
    {"name": "start_case", "description": "Start the agent on a complaint. It traces, narrows, calls the parties left, decides and asks a person when unsure.",
     "inputSchema": {"type": "object", "properties": {"complaint": {"type": "string", "description": "Complaint code, e.g. CP-2602"}}, "required": ["complaint"]}},
    {"name": "get_case", "description": "Get one case: finding, fault shares with confidence, claim, what is waiting for approval.",
     "inputSchema": {"type": "object", "properties": {"case_id": {"type": "string"}}, "required": ["case_id"]}},
    {"name": "ask_case", "description": "Ask the agent a question about a case. It answers only from the case record and cites the proof.",
     "inputSchema": {"type": "object", "properties": {"case_id": {"type": "string"}, "question": {"type": "string"}}, "required": ["case_id", "question"]}},
    {"name": "decide", "description": "Approve or reject what a case is waiting on. This files or blocks the claim; only call it when the user has decided.",
     "inputSchema": {"type": "object", "properties": {"case_id": {"type": "string"}, "decision": {"type": "string", "enum": ["approve", "reject"]}, "note": {"type": "string"}}, "required": ["case_id", "decision"]}},
]


def _status_of(f: dict) -> str:
    if f.get("error"): return "error"
    if f.get("approval") and not f.get("decision"): return "needs_approval"
    if f.get("decision") == "approve": return "filed"
    if f.get("decision") == "reject": return "rejected"
    return "working"


async def _mcp_tool(name: str, args: dict, by: str = "MCP client"):
    runner, timeout = state["runner"], state["settings"].approval_timeout_s
    if name == "list_cases":
        rows = [case_facts(c, timeout) for c in reversed(runner.cases.values())]
        want = args.get("status") or "all"
        return [{"case_id": f["id"], "code": f["code"], "title": f["title"], "status": _status_of(f), "finding": f["finding"], "lead": f["lead"],
                 "claim_eur": (f["claim"] or {}).get("amount_eur")} for f in rows if want == "all" or _status_of(f) == want]
    if name == "list_complaints":
        rows = await asyncio.to_thread(state["graph"].complaints)
        qy = (args.get("query") or "").lower()
        return [r for r in rows if not qy or qy in json.dumps(r).lower()][:25]
    if name == "start_case":
        code = str(args.get("complaint", "")).strip().upper()
        if not code: raise ValueError("complaint is required")
        return {"case_id": runner.start(code, "mcp").id, "message": "Started. Call get_case to follow it."}
    case = runner.cases.get(str(args.get("case_id", "")))
    if not case: raise ValueError("no such case_id")
    if name == "get_case":
        f = case_facts(case, timeout)
        scores = next((e.get("scores", []) for e in reversed(case.events.history) if e["kind"] == "scores"), [])
        return {**{k: f[k] for k in ("id", "code", "title", "category", "finding", "action", "approval", "decision", "claim", "follow_ups", "attachments")},
                "status": _status_of(f), "fault": [{k: s.get(k) for k in ("party_name", "share", "confidence", "rationale")} for s in scores]}
    if name == "ask_case":
        return await _ask(case, str(args.get("question", ""))[:1000], [], by)
    if name == "decide":
        if not case.decision or case.decision.done(): raise ValueError("nothing is waiting for approval on this case")
        d = args.get("decision")
        if d not in ("approve", "reject"): raise ValueError("decision must be approve or reject")
        if (args.get("note") or "").strip(): case.events.emit("note_added", by=by, text=args["note"].strip()[:1000])
        runner.approve(case.id, d, by)
        return {"ok": True, "decision": d}
    raise ValueError(f"unknown tool {name}")


@app.post("/mcp", dependencies=[Depends(polyai_key)])
async def mcp(request: Request):
    """Recourse as an MCP server (Streamable HTTP, JSON responses): Claude, Cursor or any MCP client can use the agent."""
    try:
        msg = await request.json()
    except Exception:
        return JSONResponse({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}, status_code=400)
    async def one(m: dict):
        mid, method, params = m.get("id"), m.get("method", ""), m.get("params") or {}
        if mid is None:  # a notification, such as notifications/initialized
            return None
        ok = lambda result: {"jsonrpc": "2.0", "id": mid, "result": result}
        if method == "initialize":
            return ok({"protocolVersion": params.get("protocolVersion", "2025-06-18"), "capabilities": {"tools": {"listChanged": False}},
                       "serverInfo": {"name": "recourse", "version": "1.0.0"},
                       "instructions": "Recourse investigates supply-chain problems: it traces a complaint through the knowledge graph, calls the parties it cannot rule out, scores fault with confidence and asks a person before filing a claim. Use list_cases and get_case to read, ask_case to question the agent, and decide only when the user has decided."})
        if method == "ping":
            return ok({})
        if method == "tools/list":
            return ok({"tools": MCP_TOOLS})
        if method == "tools/call":
            try:
                out = await _mcp_tool(params.get("name", ""), params.get("arguments") or {})
                return ok({"content": [{"type": "text", "text": json.dumps(out, default=str, indent=1)}], "isError": False})
            except Exception as exc:  # noqa: BLE001
                return ok({"content": [{"type": "text", "text": str(exc)}], "isError": True})
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"method not found: {method}"}}
    if isinstance(msg, list):
        out = [r for r in [await one(m) for m in msg] if r]
        return JSONResponse(out) if out else Response(status_code=202)
    r = await one(msg)
    return JSONResponse(r) if r else Response(status_code=202)


@app.get("/mcp")
async def mcp_get():
    return Response(status_code=405, headers={"Allow": "POST"})


ATTACH = ROOT / "data" / "attachments"
MAX_ATTACH = 10 * 1024 * 1024


@app.post("/api/cases/{case_id}/attachments")
async def add_attachment(case_id: str, request: Request, name: str, by: str = "dashboard"):
    """A document an approver adds to a case (a lab report, the supplier's reply). Raw file in the body."""
    case = state["runner"].cases.get(case_id)
    if not case:
        raise HTTPException(404, "no such case")
    body = await request.body()
    if not body or len(body) > MAX_ATTACH:
        raise HTTPException(413, "file is empty or larger than 10 MB")
    safe = re.sub(r"[^A-Za-z0-9._ -]", "_", name).strip()[:120] or "file"
    folder = ATTACH / re.sub(r"[^A-Za-z0-9]", "", case_id)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / safe).write_bytes(body)
    url = f"/api/cases/{case_id}/attachments/{safe}"
    case.events.emit("attachment_added", by=by[:80], name=safe, size=len(body), url=url,
                     message=f"{by[:80]} attached {safe}")
    return {"ok": True, "url": url}


@app.get("/api/cases/{case_id}/attachments/{name}")
async def get_attachment(case_id: str, name: str):
    path = ATTACH / re.sub(r"[^A-Za-z0-9]", "", case_id) / re.sub(r"[^A-Za-z0-9._ -]", "_", name)
    if not path.is_file():
        raise HTTPException(404, "no such attachment")
    return FileResponse(path, filename=path.name)


def case_facts(case, approval_timeout_s: float) -> dict:
    """Read a case's own event log into one row: what was found, what is waiting, and on whom."""
    f = {"id": case.id, "code": case.complaint_code, "trigger": case.trigger, "status": case.status,
         "started_at": None, "title": "", "category": "", "stage": "trace", "lead": None, "claim": None,
         "approval": None, "decision": None, "calls": 0, "cleared": 0, "tickets": [], "notices": 0,
         "notes": [], "closing": "", "error": "", "approval_timeout_s": approval_timeout_s,
         "finding": "", "action": "", "follow_ups": [], "attachments": []}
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
        elif kind == "attachment_added":
            f["attachments"].append({"name": ev.get("name", ""), "url": ev.get("url", ""), "by": ev.get("by", ""), "size": ev.get("size", 0)})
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
