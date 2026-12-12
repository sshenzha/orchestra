"""Offline checks of the workflow layer on the CP-2602 / CP-2770 fixtures and the illustrative marketplace flow.

    uv run pytest tests/test_workflows.py
"""
from __future__ import annotations

import asyncio
import dataclasses
import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from recourse import case_runner
from recourse.case_runner import CaseRunner
from recourse.channels import simulated
from recourse.config import get_settings
from recourse.graph import FixtureGraph
from recourse.workflows import api as workflows_api
from recourse.workflows.confidence import step_confidence
from recourse.workflows.planner import plan, rank_workflows
from recourse.workflows.runner import WorkflowRunner, eval_condition
from recourse.workflows.store import Store

DEMO = "yellow MEG from Brennmoor PET CP-2602"


@pytest.fixture(scope="module")
def settings():
    case_runner.STEP_DELAY_S = 0
    simulated.TURN_DELAY_S = 0
    return dataclasses.replace(get_settings(), poly_api_key=None, anthropic_api_key=None, anthropic_base_url=None,
                               anthropic_auth_token=None, slack_bot_token=None, phones={}, voice_party=None,
                               poly_agent_id=None, poly_outbound_token=None, phone_dry_run=False, writeback=False)


@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path / "wf.db")
    assert s.seed() == 3
    return s


def steps(store, run_id) -> dict[str, dict]:
    return {r["step_id"]: r for r in store.step_results(run_id)}


async def start(settings, store, wid, text):
    wr = WorkflowRunner(store, CaseRunner(settings, FixtureGraph(settings)))
    run = wr.start(wid, text)
    return wr, run["run_id"], await wr.wait(run["run_id"])


def open_task(store, run_id, step_id):
    return next(t for t in store.list_tasks(status="open", run_id=run_id) if t["step_id"] == step_id)


def test_ranking_picks_supplier_quality_claim(store):
    ranked = rank_workflows(DEMO, workflows=store.list_workflows())
    assert ranked[0]["workflow_id"] == "supplier_quality_claim"
    assert ranked[0]["score"] > ranked[1]["score"] and all("score" in r and r["reason"] for r in ranked)
    assert rank_workflows("Delivery two weeks late, on-time clause penalty", workflows=store.list_workflows())[0][
        "workflow_id"] == "late_delivery_penalty"
    assert rank_workflows(DEMO, business="Norvane Chemicals", workflows=store.list_workflows())[-1]["business"] == "Norvane Chemicals"


def test_plan_explains_each_step(store):
    p = {s["step_id"]: s for s in plan(store.get_workflow("supplier_quality_claim"), DEMO)}
    assert all(s["include"] and s["reason"] for s in p.values())
    assert "unless" in p["contact"]["reason"] and p["contact"]["confidence"] < 1


def test_confidence_rule():
    sr, verbal = {"grade": "system_record"}, {"grade": "verbal"}
    assert step_confidence([sr, sr]) == 0.9
    assert step_confidence([verbal, verbal]) == 0.5
    assert step_confidence([verbal]) <= 0.6
    assert step_confidence([sr, {"grade": "missing", "required": True}]) == 0.0
    assert step_confidence([sr], action_confidence=0.7) == 0.7
    assert eval_condition("score.external_share == 0", {"score": {"external_share": 0.0}})
    assert not eval_condition("narrow.to_call_count == 0", {"narrow": {"to_call_count": 4}})


def test_supplier_run_waits_for_approval_then_drafts_the_claim(settings, store):
    async def go():
        wr, rid, status = await start(settings, store, "supplier_quality_claim", DEMO)
        st = steps(store, rid)
        assert st["trace"]["status"] == "done" and st["trace"]["confidence"] == 0.9
        narrow_rank = st["narrow"]["rank"]
        assert narrow_rank[0]["label"] == "Halvard Olefins" and all("score" in r for r in narrow_rank)
        assert st["contact"]["status"] == "done"  # verbal evidence only, threshold 0.5
        # Score rests on graph records plus verbal answers: 0.72 is below 0.8, so a person reviews it.
        assert status == "waiting_human" and st["score"]["status"] == "waiting_human"
        assert st["score"]["confidence"] < 0.8 and st["approve_claim"]["status"] == "pending"
        t = open_task(store, rid, "score")
        assert "below the threshold 0.80" in t["reason"] and t["options"] == ["approve", "reject", "edit"]
        wr.resolve_task(t["id"], "approve", by="test")
        assert await wr.wait(rid) == "waiting_human"
        st = steps(store, rid)
        assert st["approve_claim"]["status"] == "waiting_human" and st["draft_claim"]["status"] == "pending"
        t = open_task(store, rid, "approve_claim")
        assert t["assignee_role"] == "quality manager" and "always needs a person" in t["reason"]
        wr.resolve_task(t["id"], "approve", note="looks right", by="test")
        assert await wr.wait(rid) == "completed"
        st = steps(store, rid)
        claim = st["draft_claim"]["output"]["claim"]
        assert claim["counterparty"] == "Halvard Olefins" and claim["amount_eur"] == 2_000_000 and claim["status"] == "approved"
        assert st["audit"]["status"] == "done"
        assert store.get_run(rid)["status"] == "completed"
        kinds = [e["kind"] for e in wr.runs[rid].events.history]
        for k in ("case_started", "trace_hop", "suspects", "call_started", "scores", "workflow_step", "task_created",
                  "approval_requested", "task_resolved", "approval_decided", "claim_drafted", "case_closed"):
            assert k in kinds, k
    asyncio.run(go())


def test_low_confidence_step_creates_a_task(settings, store):
    async def go():
        _wr, rid, status = await start(settings, store, "order_return_recovery", "Parcel arrived broken, refund please")
        st = steps(store, rid)
        assert status == "waiting_human" and st["reason"]["status"] == "waiting_human"
        assert st["reason"]["confidence"] <= 0.6  # the customer's word alone
        assert st["scans"]["status"] == "done"  # independent step ran in parallel
        assert st["group"]["status"] == "pending"
        t = open_task(store, rid, "reason")
        assert "0.50 is below the threshold 0.80" in t["reason"] and "1 verbal" in t["reason"]
    asyncio.run(go())


def test_reject_skips_dependents(settings, store):
    async def go():
        wr, rid, _ = await start(settings, store, "late_delivery_penalty", "CP-2770 delivery two weeks late, penalty")
        st = steps(store, rid)
        assert st["penalty"]["output"]["penalty_eur"] == 575_000
        t = open_task(store, rid, "approve_penalty")
        wr.resolve_task(t["id"], "reject", note="penalty disputed", by="test")
        assert await wr.wait(rid) == "rejected"
        st = steps(store, rid)
        assert st["approve_penalty"]["status"] == "rejected"
        assert st["audit"]["status"] == "skipped" and "approve_penalty was rejected" in st["audit"]["rationale"]
        assert store.get_task(t["id"])["status"] == "rejected"
    asyncio.run(go())


def test_dashboard_decision_resumes_the_run(settings, store):
    """The dashboard's POST /api/cases/{id}/decision goes through CaseRunner.approve; it must resolve the task."""
    async def go():
        wr, rid, _ = await start(settings, store, "late_delivery_penalty", "CP-2770 late delivery penalty")
        case = wr.runs[rid].ctx.case
        assert any(e["kind"] == "approval_requested" for e in case.events.history)
        assert wr.case_runner.approve(case.id, "approve", "dashboard")
        await asyncio.sleep(0)  # the decision future's callback resolves the task on the next loop turn
        assert await wr.wait(rid) == "completed"
        assert store.list_tasks(status="approved", run_id=rid)[0]["resolved_by"] == "dashboard"
    asyncio.run(go())


def test_api_rank_run_resolve(settings, tmp_path):
    app = FastAPI()
    app.include_router(workflows_api.router)
    with TestClient(app) as client:
        client.portal.call(lambda: _init(settings, tmp_path))
        assert client.post("/api/workflows/rank", json={"text": DEMO}).json()[0]["workflow_id"] == "supplier_quality_claim"
        rid = client.post("/api/run", json={"text": "Parcel arrived broken, refund please"}).json()["run_id"]
        deadline = time.time() + 20
        while time.time() < deadline:
            run = client.get(f"/api/runs/{rid}").json()
            if run["status"] == "completed":
                break
            for t in client.get("/api/tasks", params={"status": "open", "run_id": rid}).json():
                r = client.post(f"/api/tasks/{t['id']}/resolve", json={"decision": "approve", "by": "api-test"})
                assert r.status_code == 200, r.text
            time.sleep(0.05)
        assert run["status"] == "completed", run
        assert {s["step_id"]: s["status"] for s in run["steps"]}["file"] == "done"
        assert client.post(f"/api/tasks/{run['tasks'][0]['id']}/resolve", json={"decision": "approve"}).status_code == 409


async def _init(settings, tmp_path):
    workflows_api.init(CaseRunner(settings, FixtureGraph(settings)), tmp_path / "api.db")
