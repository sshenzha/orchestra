"""HTTP API for workflows, runs and tasks. Included by recourse/app.py; init() is called from its lifespan."""
from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from .planner import plan, rank_workflows
from .runner import WorkflowRunner
from .store import Store

router = APIRouter(prefix="/api", tags=["workflows"])
wf_state: dict[str, Any] = {}


def init(case_runner, db_path=None) -> WorkflowRunner:
    store = Store(db_path) if db_path else Store()
    seeded = store.seed()
    if seeded:
        print(f"[workflows] seeded {seeded} workflows into {store.path}")
    runner = WorkflowRunner(store, case_runner)
    wf_state.update(store=store, runner=runner)
    return runner


def _store() -> Store:
    if "store" not in wf_state:
        raise HTTPException(503, "workflows are not initialised")
    return wf_state["store"]


def _runner() -> WorkflowRunner:
    _store()
    return wf_state["runner"]


class Text(BaseModel):
    text: str
    business: str | None = None


class Resolve(BaseModel):
    decision: str  # approve | reject | edit
    note: str = ""
    by: str = "dashboard"
    edits: dict[str, Any] | None = None  # for edit: fields merged into the step output (e.g. {"amount_eur": 1500000})


def _summary(wf: dict) -> dict:
    return {k: wf[k] for k in ("id", "business", "name", "description", "trigger_keywords", "version", "created_at")}


@router.get("/workflows")
async def list_workflows():
    return [_summary(w) for w in _store().list_workflows()]


@router.post("/workflows")
async def create_workflow(body: dict[str, Any]):
    try:
        return _store().save_workflow(body)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/workflows/rank")
async def rank(body: Text):
    return rank_workflows(body.text, body.business, _store().list_workflows())


@router.get("/workflows/{wid}")
async def get_workflow(wid: str):
    wf = _store().get_workflow(wid)
    if not wf:
        raise HTTPException(404, "no such workflow")
    return wf


@router.post("/workflows/{wid}/run")
async def run_workflow(wid: str, body: Text):
    try:
        return _runner().start(wid, body.text)
    except KeyError as exc:
        raise HTTPException(404, "no such workflow") from exc


@router.post("/run")
async def run_best(body: Text):
    """Rank the workflows for the request, then run the best one."""
    ranked = rank_workflows(body.text, body.business, _store().list_workflows())
    if not ranked or ranked[0]["score"] == 0:
        raise HTTPException(422, {"message": "no workflow matches this request", "ranking": ranked})
    return {**_runner().start(ranked[0]["workflow_id"], body.text), "ranking": ranked}


@router.get("/runs")
async def list_runs():
    return _store().list_runs()


@router.get("/runs/{rid}")
async def get_run(rid: str):
    run = _store().get_run(rid)
    if not run:
        raise HTTPException(404, "no such run")
    rs = _runner().runs.get(rid)
    run["case_id"] = rs.ctx.case.id if rs else None
    wf = _store().get_workflow(run["workflow_id"])
    if wf:
        run["plan"] = plan(wf, run["request_text"])
    return run


@router.get("/runs/{rid}/events")
async def run_events(rid: str):
    rs = _runner().runs.get(rid)
    if not rs:
        raise HTTPException(404, "no such run in memory")

    async def gen():
        async for ev in rs.events.stream():
            yield f"data: {json.dumps(ev, default=str)}\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


@router.get("/tasks")
async def list_tasks(status: str | None = None, run_id: str | None = None):
    return _store().list_tasks(status=status, run_id=run_id)


@router.get("/tasks/{tid}")
async def get_task(tid: str):
    task = _store().get_task(tid)
    if not task:
        raise HTTPException(404, "no such task")
    return task


@router.post("/tasks/{tid}/resolve")
async def resolve_task(tid: str, body: Resolve):
    try:
        return _runner().resolve_task(tid, body.decision, body.note, body.by, body.edits)
    except KeyError as exc:
        raise HTTPException(404, "no such task") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from exc
