"""Run a workflow: steps in dependency order, independent steps in parallel, people in the loop.

After each step: if it requires a person, or its confidence is below its threshold, a Task is created and the
step waits (status waiting_human); its dependents wait too. Resolving the task resumes the run:
approve / edit -> the step is done (edit merges `edits` into its output); reject -> the step is rejected and
every step that depends on it, directly or not, is skipped with the reason.

Events go to the run's CaseEvents, the same mechanism the dashboard's case SSE uses. The engine actions also
emit their usual case events (trace_hop, suspects, call_started, scores, claim_drafted ...).
Dashboard bridge: every step also emits `workflow_step` on the case stream; an open task emits
`approval_requested` (items, approver, department) and arms case.decision, so POST /api/cases/{id}/decision
(and the Slack buttons, through CaseRunner.approve) resolve the task and resume the run. Resolving through
/api/tasks/{id}/resolve emits `approval_decided`. The run ends with `case_closed`.
Run state lives in memory: a run waiting on a task cannot resume after a server restart.
"""
from __future__ import annotations

import asyncio
import re
from typing import Any

import yaml

from ..case_runner import Case
from ..models import now_iso, to_dict
from .actions import ACTIONS, ActionResult, RunContext
from .confidence import evidence_summary, step_confidence
from .planner import plan
from .store import Store

FINISHED_OK = ("done", "skipped")


def eval_condition(expr: str, outputs: dict[str, dict[str, Any]]) -> bool:
    """`step.key op literal`, joined by ` or ` / ` and ` (no mixing). Ops: == != < <= > >=. Missing keys are null."""
    expr = (expr or "").strip()
    if not expr:
        return False
    if " or " in expr:
        return any(eval_condition(p, outputs) for p in expr.split(" or "))
    if " and " in expr:
        return all(eval_condition(p, outputs) for p in expr.split(" and "))
    m = re.fullmatch(r"([\w-]+)\.([\w-]+)\s*(==|!=|<=|>=|<|>)\s*(.+)", expr)
    if not m:
        raise ValueError(f"cannot read condition '{expr}'")
    step, key, op, raw = m.groups()
    left = (outputs.get(step) or {}).get(key)
    right = yaml.safe_load(raw)
    try:
        return {"==": left == right, "!=": left != right}.get(op) if op in ("==", "!=") else \
            {"<": left < right, "<=": left <= right, ">": left > right, ">=": left >= right}[op]
    except TypeError:  # None compared with a number
        return False


class RunState:
    def __init__(self, run_id: str, workflow: dict[str, Any], ctx: RunContext):
        self.run_id = run_id
        self.workflow = workflow
        self.steps = {s["id"]: s for s in workflow["definition"]["steps"]}
        self.status = {sid: "pending" for sid in self.steps}
        self.blocked: set[str] = set()  # rejected, failed, or skipped because of one of those
        self.ctx = ctx
        self.lock = asyncio.Lock()
        self.settled = asyncio.Event()  # set whenever the run stops: waiting, completed, failed
        self.task: asyncio.Task | None = None
        self.run_status = "running"

    @property
    def events(self):
        return self.ctx.case.events


class WorkflowRunner:
    def __init__(self, store: Store, case_runner):
        self.store = store
        self.case_runner = case_runner
        self.runs: dict[str, RunState] = {}

    # ---------- start ----------
    def start(self, workflow_id: str, request_text: str, complaint: str | None = None,
              trigger: str | None = None) -> dict[str, Any]:
        wf = self.store.get_workflow(workflow_id)
        if not wf:
            raise KeyError(workflow_id)
        run_id = self.store.create_run(workflow_id, request_text)
        case = Case(complaint or "", trigger=trigger or f"workflow {workflow_id}", trigger_text=request_text)
        case.status = "running"
        self.case_runner.cases[case.id] = case  # /api/cases/{case_id}/events works for runs too
        ctx = RunContext(run_id=run_id, request_text=request_text, runner=self.case_runner, case=case)
        rs = RunState(run_id, wf, ctx)
        self.runs[run_id] = rs
        steps_plan = plan(wf, request_text)
        for sid in rs.steps:
            self.store.save_step(run_id, sid, status="pending")
        head = f"Complaint {complaint} received via {case.trigger}" if complaint else f"Workflow {wf['name']} started"
        rs.events.emit("case_started", workflow_id=workflow_id, run_id=run_id,
                       message=f"{head} (run {run_id}): \"{request_text}\"")
        rs.events.emit("run_started", run_id=run_id, workflow_id=workflow_id, workflow=wf["name"], plan=steps_plan,
                       message=f"Workflow {wf['name']} started: \"{request_text}\"")
        rs.task = asyncio.create_task(self._drive(rs))
        return {"run_id": run_id, "case_id": case.id, "workflow_id": workflow_id, "plan": steps_plan}

    async def wait(self, run_id: str, timeout: float = 30) -> str:
        """Wait until the run stops (waiting for a person, completed or failed); returns its status."""
        rs = self.runs[run_id]
        await asyncio.wait_for(rs.settled.wait(), timeout)
        if rs.task:
            await asyncio.wait_for(asyncio.shield(rs.task), timeout)
        return rs.run_status

    # ---------- drive ----------
    async def _drive(self, rs: RunState) -> None:
        async with rs.lock:
            rs.settled.clear()
            self._set_run(rs, "running")
            while True:
                self._block_dependents(rs)
                ready = [sid for sid, st in rs.status.items() if st == "pending"
                         and all(rs.status[d] in FINISHED_OK and d not in rs.blocked for d in rs.steps[sid]["depends_on"])]
                if not ready:
                    break
                await asyncio.gather(*(self._exec(rs, sid) for sid in ready))
            self._finish(rs)

    def _block_dependents(self, rs: RunState) -> None:
        changed = True
        while changed:
            changed = False
            for sid, st in rs.status.items():
                if st != "pending":
                    continue
                bad = next((d for d in rs.steps[sid]["depends_on"] if d in rs.blocked), None)
                if bad:
                    why = f"Skipped because {bad} was {rs.status[bad] if rs.status[bad] != 'skipped' else 'skipped'}."
                    rs.status[sid] = "skipped"
                    rs.blocked.add(sid)
                    self.store.save_step(rs.run_id, sid, status="skipped", rationale=why, ended_at=now_iso())
                    self._step_event(rs, sid, "skipped", rationale=why)
                    changed = True

    def _finish(self, rs: RunState) -> None:
        st = set(rs.status.values())
        if "waiting_human" in st:
            status = "waiting_human"
            rs.events.emit("run_waiting", run_id=rs.run_id,
                           waiting=[s for s, v in rs.status.items() if v == "waiting_human"],
                           message="Waiting for a person to resolve a task")
        else:
            status = "failed" if "failed" in st else "rejected" if "rejected" in st else "completed"
            rs.ctx.case.status = "closed"
            rs.events.emit("run_finished", run_id=rs.run_id, status=status,
                           steps={s: v for s, v in rs.status.items()}, message=f"Run {status}")
            claim = rs.ctx.state.get("claim")
            closing = (f"Claim {claim.status}: EUR {claim.amount_eur:,.0f} against {claim.counterparty}" if claim
                       else f"Workflow run {status}")
            rs.events.emit("case_closed", message=closing,
                           result={"run_id": rs.run_id, "status": status, "claim": to_dict(claim) if claim else None})
        self._set_run(rs, status)
        rs.settled.set()

    def _set_run(self, rs: RunState, status: str) -> None:
        rs.run_status = status
        self.store.set_run_status(rs.run_id, status)

    async def _exec(self, rs: RunState, sid: str) -> None:
        step, ctx = rs.steps[sid], rs.ctx
        started = now_iso()
        if step.get("skip_if"):
            try:
                skip = eval_condition(step["skip_if"], ctx.outputs)
            except ValueError as exc:
                skip, why = False, str(exc)
            if skip:
                why = f"Skipped: {step['skip_if']} is true."
                rs.status[sid] = "skipped"
                ctx.outputs[sid] = {}
                self.store.save_step(rs.run_id, sid, status="skipped", rationale=why, started_at=started, ended_at=now_iso())
                self._step_event(rs, sid, "skipped", rationale=why)
                return
        rs.status[sid] = "running"
        self.store.save_step(rs.run_id, sid, status="running", started_at=started)
        self._step_event(rs, sid, "running", rationale=f"Step {step['name']} started")
        try:
            result: ActionResult = await ACTIONS[step["action"]](ctx, step.get("inputs") or {})
        except Exception as exc:  # noqa: BLE001
            rs.status[sid] = "failed"
            rs.blocked.add(sid)
            why = f"{type(exc).__name__}: {exc}"
            self.store.save_step(rs.run_id, sid, status="failed", rationale=why, ended_at=now_iso())
            self._step_event(rs, sid, "failed", rationale=why)
            return
        conf = step_confidence(result.evidence, result.confidence)
        ctx.outputs[sid] = result.output
        ctx.results[sid] = result
        threshold = step["confidence_threshold"]
        needs_person = step["requires_human"] or conf < threshold
        status = "waiting_human" if needs_person else "done"
        rs.status[sid] = status
        self.store.save_step(rs.run_id, sid, status=status, score=result.score, confidence=conf, rank=result.rank,
                             rationale=result.rationale, evidence=result.evidence, output=result.output,
                             ended_at=None if needs_person else now_iso())
        self._step_event(rs, sid, status, score=result.score, confidence=conf, threshold=threshold,
                         rationale=result.rationale, rank=result.rank, evidence=result.evidence)
        if needs_person:
            self._open_task(rs, step, result, conf)

    def _step_event(self, rs: RunState, sid: str, status: str, **f: Any) -> None:
        step = rs.steps[sid]
        rs.events.emit("workflow_step", run_id=rs.run_id, step_id=sid, name=step["name"], action=step["action"],
                       status=status, message=f"{step['name']}: {f.get('rationale') or status}", **f)

    def _arm_decision(self, rs: RunState) -> None:
        """Point case.decision at the oldest open task, so the dashboard's /decision and Slack resolve it."""
        case = rs.ctx.case
        if case.decision is not None and not case.decision.done():
            return
        open_tasks = sorted(self.store.list_tasks(status="open", run_id=rs.run_id), key=lambda t: t["created_at"])
        if not open_tasks:
            return
        task = open_tasks[0]
        step = rs.steps[task["step_id"]]
        why = "approval always required" if step["requires_human"] else "below threshold"
        items = [f"{task['title']} (confidence {task['confidence']:.2f} vs threshold {task['threshold']:.2f}; {why})"]
        items += (rs.ctx.outputs.get(task["step_id"]) or {}).get("items") or []
        role = step.get("assignee_role") or "operations manager"
        case.decision = asyncio.get_running_loop().create_future()
        case.decision.add_done_callback(lambda fut, tid=task["id"]: self._decided(rs, tid, fut))
        rs.events.emit("approval_requested", items=items, approver=role, department=role.split()[0].capitalize(),
                       task_id=task["id"], run_id=rs.run_id, step_id=task["step_id"],
                       message="Waiting for a person to approve on the dashboard, in Slack or via /api/tasks")
        notifier = getattr(self.case_runner, "notifier", None)
        if notifier:
            asyncio.create_task(notifier.request_approval(case, items, rs.ctx.state.get("claim")))

    def _decided(self, rs: RunState, task_id: str, fut: asyncio.Future) -> None:
        """case.decision was set by CaseRunner.approve (dashboard /decision endpoint or Slack)."""
        if fut.cancelled():
            return
        task = self.store.get_task(task_id)
        if not task or task["status"] != "open":
            return
        decision, by = fut.result()
        note = next((e.get("text", "") for e in reversed(rs.events.history) if e["kind"] == "note_added"), "")
        try:
            self.resolve_task(task_id, "reject" if decision == "reject" else "approve", note=note, by=by)
        except Exception as exc:  # noqa: BLE001
            rs.events.emit("task_error", task_id=task_id, message=str(exc))

    def _open_task(self, rs: RunState, step: dict, result: ActionResult, conf: float) -> None:
        threshold = step["confidence_threshold"]
        why = ("This step always needs a person's approval." if step["requires_human"] else
               f"Confidence {conf:.2f} is below the threshold {threshold:.2f}.")
        if step["requires_human"]:
            why += f" Confidence {conf:.2f} (threshold {threshold:.2f})."
        items = result.output.get("items") if isinstance(result.output, dict) else None
        reason = (f"{why} Evidence: {evidence_summary(result.evidence)}. {result.rationale}"
                  + (" Items: " + "; ".join(items) + "." if items else ""))
        task = self.store.create_task(rs.run_id, step["id"], title=f"{step['name']}: {result.rationale}"[:160],
                                      reason=reason, confidence=conf, threshold=threshold,
                                      assignee_role=step.get("assignee_role") or "operations manager")
        rs.events.emit("task_created", run_id=rs.run_id, step_id=step["id"], task=task, message=task["title"])
        self._arm_decision(rs)

    # ---------- people ----------
    def resolve_task(self, task_id: str, decision: str, note: str = "", by: str = "dashboard",
                     edits: dict[str, Any] | None = None) -> dict[str, Any]:
        if decision not in ("approve", "reject", "edit"):
            raise ValueError("decision must be approve, reject or edit")
        task = self.store.get_task(task_id)
        if not task:
            raise KeyError(task_id)
        if task["status"] != "open":
            raise RuntimeError(f"task is already {task['status']}")
        rs = self.runs.get(task["run_id"])
        if not rs:
            raise RuntimeError("this run is no longer in memory (server restarted); start a new run")
        sid = task["step_id"]
        resolution = {"decision": decision, "note": note, "by": by, "edits": edits or {}}
        status = {"approve": "approved", "reject": "rejected", "edit": "edited"}[decision]
        task = self.store.resolve_task(task_id, status, resolution, by)
        rs.ctx.resolutions[sid] = resolution
        if decision == "reject":
            rs.status[sid] = "rejected"
            rs.blocked.add(sid)
            self.store.save_step(rs.run_id, sid, status="rejected", ended_at=now_iso(),
                                 rationale=f"Rejected by {by}" + (f": {note}" if note else "."))
        else:
            out = {**(rs.ctx.outputs.get(sid) or {}), **(edits or {})}
            rs.ctx.outputs[sid] = out
            rs.status[sid] = "done"
            self.store.save_step(rs.run_id, sid, status="done", output=out, ended_at=now_iso())
        rs.events.emit("task_resolved", run_id=rs.run_id, step_id=sid, task=task,
                       message=f"{decision} by {by}" + (f": {note}" if note else ""))
        rs.events.emit("approval_decided", decision="reject" if decision == "reject" else "approve", by=by,
                       task_id=task_id, message=f"{decision} by {by}")
        case = rs.ctx.case
        if case.decision is not None and not case.decision.done():
            case.decision.set_result((decision, by))  # its callback sees the task is no longer open
        case.decision = None
        self._arm_decision(rs)  # the next open task, if any
        rs.settled.clear()  # so wait() blocks until the resumed run stops again
        rs.task = asyncio.create_task(self._drive(rs))
        return task
