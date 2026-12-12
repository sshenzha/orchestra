"""FastAPI app: start a case, stream it to the dashboard (SSE), approve it.

    uvicorn recourse.app:app --reload --port 8000     then open http://localhost:8000
"""
from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel

from .case_runner import CaseRunner
from .config import ROOT, get_settings
from .graph import connect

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
          f"voice_party={settings.voice_party}")
    yield
    if slack_task:
        slack_task.cancel()


app = FastAPI(title="Recourse", lifespan=lifespan)


class StartCase(BaseModel):
    complaint: str = "CP-2602"
    trigger: str = "dashboard"


class Decision(BaseModel):
    decision: str = "approve"  # approve | reject
    by: str = "dashboard"


@app.get("/")
async def index():
    return FileResponse(STATIC / "index.html")


@app.get("/api/status")
async def status():
    s = state["settings"]
    return {"graph": "live" if getattr(state["graph"], "live", False) else "fixture", "claude": s.has_claude,
            "polyai": s.has_poly, "slack": s.has_slack, "voice_party": s.voice_party}


@app.post("/api/cases")
async def start_case(body: StartCase):
    case = state["runner"].start(body.complaint.strip().upper(), body.trigger)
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


@app.post("/api/cases/{case_id}/decision")
async def decide(case_id: str, body: Decision):
    if not state["runner"].approve(case_id, body.decision, body.by):
        raise HTTPException(409, "nothing is waiting for approval on this case")
    return {"ok": True}
