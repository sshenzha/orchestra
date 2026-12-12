# Workflows and tasks: contract for the dashboard

A workflow is a named list of steps (YAML in `data/workflows/`, stored in SQLite at `data/recourse.db`, seeded on
startup when the table is empty). A run executes the steps in dependency order; independent steps run in parallel.
After each step, if the step `requires_human` or its confidence is below its `confidence_threshold` (default 0.8),
a **Task** is opened and the step waits. Approve or edit resumes the run. Reject marks the step rejected and skips
every step that depends on it, with the reason.

Seeded workflows: `supplier_quality_claim` (CP-2602, reuses the case engine), `late_delivery_penalty` (CP-2770,
the K-210 story), `order_return_recovery` (marketplace, illustrative stub data, labelled `[illustrative]`).

## Confidence (deterministic)

Evidence grades: `system_record` 0.9, `signed_document` 0.8, `verbal` 0.5, `missing` 0.
Step confidence = average grade weight, capped by the weakest `required` item, capped at 0.6 when nothing is stronger
than verbal, and capped by the action's own confidence if it reports one (for example the lead fault score).
Every ranked list (suspects, fault shares, workflows) carries a per-item `score`.

## Task JSON

```json
{
  "id": "f8c84377", "run_id": "bb021ee6", "step_id": "approve_claim",
  "title": "Approve the claim: Claim EUR 2,000,000 against Halvard Olefins for 90% of the loss, reply by 2027-02-10.",
  "reason": "This step always needs a person's approval. Confidence 0.73 (threshold 0.80). Evidence: 5 system records, 1 signed document, 4 verbal. ... Items: ...",
  "confidence": 0.73, "threshold": 0.8,
  "options": ["approve", "reject", "edit"],
  "assignee_role": "quality manager",
  "status": "open",                      // open | approved | rejected | edited
  "resolution": null,                    // {decision, note, by, edits} once resolved
  "resolved_by": null, "created_at": "2026-12-12T17:49:48+00:00", "resolved_at": null
}
```

## Endpoints

| Method | Path | Body | Returns |
| --- | --- | --- | --- |
| GET | `/api/workflows` | | workflow summaries |
| POST | `/api/workflows` | a workflow definition (same shape as the YAML) | saved workflow (version bumps on re-save) |
| GET | `/api/workflows/{id}` | | workflow with `definition` |
| POST | `/api/workflows/rank` | `{text, business?}` | `[{workflow_id, name, business, score, reason}]`, best first |
| POST | `/api/workflows/{id}/run` | `{text}` | `{run_id, case_id, workflow_id, plan}` |
| POST | `/api/run` | `{text, business?}` | ranks, runs the best: `{run_id, case_id, workflow_id, plan, ranking}` |
| GET | `/api/runs` | | latest runs |
| GET | `/api/runs/{id}` | | run with `steps` (status, score, confidence, rank, rationale, evidence, output), `tasks`, `plan`, `case_id` |
| GET | `/api/runs/{id}/events` | | SSE stream of the run's events |
| GET | `/api/tasks?status=open&run_id=` | | tasks, newest first |
| GET | `/api/tasks/{id}` | | one task |
| POST | `/api/tasks/{id}/resolve` | `{decision: approve\|reject\|edit, note, by, edits?}` | the resolved task. 409 if already resolved |

`edits` (with `edit`) is merged into the step output; on `approve_claim` an `amount_eur` edit changes the claim.

Step status: `pending`, `running`, `done`, `waiting_human`, `skipped`, `rejected`, `failed`.
Run status: `running`, `waiting_human`, `completed`, `rejected`, `failed`.

## Events (on the run's stream, which is also a case stream)

Each run creates a case, so it shows in `GET /api/cases` and `/api/cases/{case_id}/events` too.

- `case_started`, `run_started` (`plan`), `run_waiting`, `run_finished` (`status`), `case_closed` (`result.claim`)
- `workflow_step`: `step_id, name, action, status, score, confidence, threshold, rationale, rank, evidence`
- `task_created` (`task`), `task_resolved` (`task`)
- `approval_requested` (`items, approver, department, task_id, step_id`) and `approval_decided` (`decision, by`):
  the existing task board picks these up. `POST /api/cases/{case_id}/decision {decision, by, note}` (and Slack)
  resolves the oldest open task of that run and resumes it.
- Engine events from the Norvane steps, as in a normal case: `classified`, `trace_hop`, `radius`, `suspects`,
  `call_started`, `call_ended`, `scores`, `claim_drafted`, `notices_drafted`, `writeback`, `work_item`

## Curl walkthrough

```bash
uv run uvicorn recourse.app:app --port 8000
curl -s -XPOST localhost:8000/api/workflows/rank -H 'content-type: application/json' \
  -d '{"text":"yellow MEG from Brennmoor PET CP-2602"}'
RUN=$(curl -s -XPOST localhost:8000/api/run -H 'content-type: application/json' \
  -d '{"text":"yellow MEG from Brennmoor PET CP-2602"}' | python3 -c 'import json,sys;print(json.load(sys.stdin)["run_id"])')
curl -s "localhost:8000/api/tasks?status=open&run_id=$RUN"     # first: Score fault, 0.72 < 0.80
TASK=$(curl -s "localhost:8000/api/tasks?status=open&run_id=$RUN" | python3 -c 'import json,sys;print(json.load(sys.stdin)[0]["id"])')
curl -s -XPOST localhost:8000/api/tasks/$TASK/resolve -H 'content-type: application/json' -d '{"decision":"approve","by":"rasal"}'
# then: Approve the claim (always needs a person). Resolve it the same way, then:
curl -s localhost:8000/api/runs/$RUN                           # status completed, draft_claim output has the claim
```

Runs that wait on a task live in memory: after a server restart they cannot resume (start a new run).
