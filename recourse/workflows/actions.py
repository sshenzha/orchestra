"""Action registry: name -> async fn(ctx, inputs) -> ActionResult.

The Norvane actions wrap the existing engine (graph.investigate, narrowing.narrow, CaseRunner._contact,
scoring.score, claims.draft_claim / draft_notices, writeback.write_case / record_review) and emit the same
events as recourse/case_runner.py, so the dashboard can draw a workflow run like a case. Nothing is
reimplemented: the actions only split the case runner into steps.

The marketplace actions (order_*) use clearly labelled illustrative stub data.
"""
from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from .. import case_runner as engine
from ..claims import draft_claim, draft_notices
from ..goals import build_goal
from ..graph import SUPERVISOR_ROLE
from ..models import CallGoal, FaultScore, Party, to_dict
from ..narrowing import eur, narrow
from ..parties import build_party, contract_for, route
from ..scoring import needs_human, score
from ..writeback import record_review, write_case


@dataclass
class ActionResult:
    output: dict[str, Any]
    evidence: list[dict[str, Any]]  # {id, kind, grade: system_record|signed_document|verbal|missing, text, required?}
    score: float | None = None  # 0..1, what the step found (top suspect prior, lead fault share, ...)
    confidence: float | None = None  # the action's own confidence; the step takes min(this, evidence rule)
    rank: list[dict[str, Any]] | None = None  # ranked list, each item with its own score
    rationale: str = ""  # one plain sentence


@dataclass
class RunContext:
    run_id: str
    request_text: str
    runner: Any  # recourse.case_runner.CaseRunner: settings, graph, channels
    case: Any  # recourse.case_runner.Case: its CaseEvents feed the SSE stream
    outputs: dict[str, dict[str, Any]] = field(default_factory=dict)  # step id -> output, for skip_if and later steps
    state: dict[str, Any] = field(default_factory=dict)  # live engine objects: inv, nar, goals, parties, responses ...
    resolutions: dict[str, dict[str, Any]] = field(default_factory=dict)  # step id -> human decision
    results: dict[str, ActionResult] = field(default_factory=dict)  # step id -> what the step returned

    @property
    def emit(self):
        return self.case.events.emit

    @property
    def settings(self):
        return self.runner.settings


Action = Callable[[RunContext, dict[str, Any]], Awaitable[ActionResult]]
ACTIONS: dict[str, Action] = {}


def action(name: str):
    def wrap(fn: Action) -> Action:
        ACTIONS[name] = fn
        return fn
    return wrap


def _grade_engine_evidence(ev_id: str, summary: str, source: str = "") -> dict[str, Any]:
    """Graph facts are system records; what a party said on a call is verbal."""
    verbal = source.startswith("call:") or ev_id.startswith("C-")
    return {"id": ev_id, "kind": "call_answer" if verbal else "graph_fact",
            "grade": "verbal" if verbal else "system_record", "text": summary}


def _all_evidence(ctx: RunContext) -> dict[str, dict[str, Any]]:
    nar = ctx.state.get("nar")
    found: dict[str, dict[str, Any]] = {}
    for sp in (nar.suspects if nar else []):
        for e in sp.evidence:
            found[e.id] = _grade_engine_evidence(e.id, e.summary, e.source)
    for resp in (ctx.state.get("responses") or {}).values():
        for e in resp.evidence:
            found[e.id] = _grade_engine_evidence(e.id, e.summary, e.source)
    return found


# ---------------------------------------------------------------- Norvane engine steps

@action("trace_complaint")
async def trace_complaint(ctx: RunContext, inputs: dict) -> ActionResult:
    code = inputs.get("complaint") or ctx.case.complaint_code or await ctx.runner.resolve_complaint(ctx.request_text)
    ctx.case.complaint_code = code
    emit = ctx.emit
    emit("complaint_resolved", complaint=code, message=f"Request maps to complaint {code}")
    inv = await asyncio.to_thread(ctx.runner.graph.investigate, code)
    nar = narrow(inv)
    ctx.state.update(inv=inv, nar=nar)
    cp = inv["complaint"]
    emit("trace_source", message=f"Graph source: {inv.get('source')}")
    emit("classified", category=nar.category, label=nar.label, message=f"Complaint type: {nar.label}")
    for hop in nar.hops:
        emit("trace_hop", **hop)
        await asyncio.sleep(engine.STEP_DELAY_S)
    emit("radius", **nar.radius)
    evidence = [{"id": cp["code"], "kind": "complaint", "grade": "system_record", "required": True,
                 "text": f"{cp['customer']}: \"{cp['text']}\" on delivery {cp.get('shipment')}"}]
    evidence += [{"id": f"hop-{i}", "kind": "trace_hop", "grade": "system_record",
                  "text": str(h.get("label") or h.get("name") or h.get("message") or h)[:200]}
                 for i, h in enumerate(nar.hops, 1)]
    stats = {s["label"]: s["value"] for s in (nar.radius.get("stats") or [])}
    return ActionResult(
        output={"complaint": code, "customer": cp["customer"], "shipment": cp.get("shipment"), "category": nar.category,
                "label": nar.label, "source": inv.get("source"), "hops": len(nar.hops), "radius": stats},
        evidence=evidence, score=1.0,
        rationale=f"Traced {code} ({nar.label.lower()}) through {len(nar.hops)} records in the {inv.get('source')} graph.")


@action("narrow_suspects")
async def narrow_suspects(ctx: RunContext, inputs: dict) -> ActionResult:
    nar = ctx.state["nar"]
    ctx.emit("suspects", suspects=[to_dict(x) for x in nar.suspects], message=nar.not_called)
    rank = sorted(({"id": s.sid, "label": s.name, "role": s.role, "score": round(s.prior, 2), "confidence": s.confidence,
                    "decision": s.decision, "reason": s.reason} for s in nar.suspects), key=lambda r: -r["score"])
    evidence = [_grade_engine_evidence(e.id, e.summary, e.source) for s in nar.suspects for e in s.evidence]
    to_call = nar.to_call
    top = rank[0] if rank else None
    return ActionResult(
        output={"to_call": [s.name for s in to_call], "to_call_count": len(to_call),
                "tickets": [s.name for s in nar.suspects if s.decision == "ticket"],
                "cleared_count": sum(1 for s in nar.suspects if s.decision == "cleared"), "not_called": nar.not_called},
        evidence=evidence, score=top["score"] if top else 0.0, rank=rank,
        rationale=(f"The records point most at {top['label']} ({top['score']:.0%}); {len(to_call)} parties left to contact."
                   if top else "The records name no suspect."))


@action("contact_parties")
async def contact_parties(ctx: RunContext, inputs: dict) -> ActionResult:
    inv, nar, s = ctx.state["inv"], ctx.state["nar"], ctx.settings
    goals: dict[str, CallGoal] = {}
    parties: list[Party] = []
    only = set(inputs.get("only") or [])  # party sids or roles; empty means everyone the narrowing left to call
    for sp in nar.to_call:
        if only and sp.sid not in only and sp.role not in only:
            continue
        goal = build_goal(sp, inv, nar.category, s.company)
        goals[sp.sid] = goal
        parties.append(build_party(sp, goal, nar.category))
    route(parties, s)
    results = await asyncio.gather(*(ctx.runner._contact(ctx.case, p, goals[p.sid]) for p in parties))
    responses = {r.party_sid: r for r in results}
    ctx.state.update(goals=goals, parties=parties, responses=responses)
    evidence = []
    for p in parties:
        r = responses[p.sid]
        if r.status != "completed" or not r.evidence:
            evidence.append({"id": f"M-{p.sid}", "kind": "call_answer", "grade": "missing",
                             "text": f"No usable answers from {p.name} ({r.status})"})
        evidence += [_grade_engine_evidence(e.id, e.summary, e.source) for e in r.evidence]
    done = sum(1 for r in results if r.status == "completed")
    return ActionResult(
        output={"contacted": [{"party": p.name, "sid": p.sid, "status": responses[p.sid].status,
                               "channel": responses[p.sid].channel_used, "summary": responses[p.sid].summary}
                              for p in parties]},
        evidence=evidence, score=round(done / len(parties), 2) if parties else 1.0,
        rationale=f"{done} of {len(parties)} parties answered, in parallel.")


@action("score_fault")
async def score_fault(ctx: RunContext, inputs: dict) -> ActionResult:
    nar = ctx.state["nar"]
    responses, goals = ctx.state.get("responses") or {}, ctx.state.get("goals") or {}
    scores = score(nar.suspects, responses, goals)
    ctx.state["scores"] = scores
    all_ev = _all_evidence(ctx)
    ctx.emit("scores", scores=[to_dict(f) for f in scores], evidence={k: v for k, v in all_ev.items()})
    lead = max((f for f in scores if f.party_sid != "unknown" and f.share > 0), key=lambda f: f.share, default=None)
    external = max((f for f in scores if f.party_sid.startswith(("supplier:", "carrier:")) and f.share > 0),
                   key=lambda f: f.share, default=None)
    ctx.state.update(lead=lead, external=external)
    review = [f for f in scores if needs_human(f, ctx.settings.auto_approve_confidence)]
    rank = sorted(({"id": f.party_sid, "label": f.party_name, "score": f.share, "confidence": f.confidence,
                    "rationale": f.rationale} for f in scores), key=lambda r: -r["score"])
    evidence = [all_ev[i] for i in (lead.evidence_ids if lead else []) if i in all_ev]
    if not evidence:
        evidence = [{"id": "no-lead", "kind": "fault", "grade": "missing", "text": "No party carries a share of the fault"}]
    return ActionResult(
        output={"lead": lead.party_name if lead else None, "lead_sid": lead.party_sid if lead else None,
                "lead_share": lead.share if lead else 0.0, "external": external.party_name if external else None,
                "external_share": external.share if external else 0.0,
                "review": [f"{f.party_name}: {f.share:.0%} fault at confidence {f.confidence:.2f}" for f in review]},
        evidence=evidence, score=lead.share if lead else 0.0, confidence=lead.confidence if lead else None, rank=rank,
        rationale=(f"{lead.party_name} carries {lead.share:.0%} of the fault at confidence {lead.confidence:.2f}. {lead.rationale}"
                   if lead else "No party carries a share of the fault."))


@action("propose_claim")
async def propose_claim(ctx: RunContext, inputs: dict) -> ActionResult:
    """Price the claim against the outside party with the largest share, for a person to approve."""
    inv, nar, s = ctx.state["inv"], ctx.state["nar"], ctx.settings
    external: FaultScore | None = ctx.state.get("external")
    if not external:
        return ActionResult(output={"claim": None, "items": []}, evidence=[{"id": "no-claim", "kind": "claim",
                            "grade": "missing", "text": "No outside party is at fault"}], rationale="Nothing to claim.")
    role = external.party_sid.split(":", 1)[0]
    party = next((p for p in ctx.state.get("parties") or [] if p.sid == external.party_sid), None) or Party(
        external.party_sid, role, external.party_name, contract=contract_for(external.party_sid, role))
    claim = draft_claim(inv, nar, party, external, (ctx.state.get("responses") or {}).get(party.sid), s.company)
    ctx.state.update(claim=claim, claim_party=party)
    items = [f"Claim {eur(claim.amount_eur)} against {claim.counterparty}"] if claim.amount_eur >= s.auto_approve_max_eur else []
    items += ctx.outputs.get("score", {}).get("review", [])
    ctx.state["items"] = items
    all_ev = _all_evidence(ctx)
    evidence = [all_ev[i] for i in claim.evidence_ids if i in all_ev]
    if party.contract:
        evidence.append({"id": f"contract-{party.sid}", "kind": "contract", "grade": "signed_document",
                         "text": f"{party.contract.get('basis', 'Contract terms')} (cap {eur(party.contract.get('liability_cap_eur'))})"})
    return ActionResult(
        output={"counterparty": claim.counterparty, "amount_eur": claim.amount_eur, "uncovered_eur": claim.uncovered_eur,
                "deadline": claim.deadline, "basis": claim.basis, "items": items},
        evidence=evidence, score=external.share, confidence=external.confidence,
        rationale=f"Claim {eur(claim.amount_eur)} against {claim.counterparty} for {external.share:.0%} of the loss, "
                  f"reply by {claim.deadline}.")


def _decision(ctx: RunContext, step_id: str) -> tuple[str, str, dict]:
    res = ctx.resolutions.get(step_id) or {}
    return res.get("decision", "approve"), res.get("by", "auto"), res


@action("draft_claim")
async def draft_claim_action(ctx: RunContext, inputs: dict) -> ActionResult:
    inv, nar, s = ctx.state["inv"], ctx.state["nar"], ctx.settings
    claim = ctx.state.get("claim")
    approval = inputs.get("approval_step", "approve_claim")
    decision, by, res = _decision(ctx, approval)
    if claim:
        if (amount := (res.get("edits") or {}).get("amount_eur")) is not None:
            claim.amount_eur = round(float(amount), 2)
        claim.status = "approved" if decision in ("approve", "edit") else "on hold"
        ctx.emit("claim_drafted", claim=to_dict(claim),
                 message=f"{eur(claim.amount_eur)} against {claim.counterparty}, reply by {claim.deadline}")
    notices = draft_notices(inv, nar, ctx.state.get("responses") or {}, ctx.state.get("parties") or [],
                            ctx.state.get("lead"), s.company)
    ctx.state["notices"] = notices
    ctx.emit("notices_drafted", notices=notices, message=f"{len(notices)} customer notices drafted")
    evidence = [{"id": f"approval-{approval}", "kind": "approval", "grade": "system_record",
                 "text": f"{decision} by {by}" + (f": {res['note']}" if res.get("note") else "")}]
    if claim:
        evidence.append({"id": "claim-text", "kind": "claim", "grade": "system_record", "text": claim.text[:300]})
    return ActionResult(
        output={"claim": to_dict(claim) if claim else None, "notices": len(notices)},
        evidence=evidence, score=1.0 if claim else 0.0,
        rationale=(f"Claim {claim.status}: {eur(claim.amount_eur)} against {claim.counterparty}; {len(notices)} notices drafted."
                   if claim else f"No claim; {len(notices)} notices drafted."))


@action("raise_work_items")
async def raise_work_items(ctx: RunContext, inputs: dict) -> ActionResult:
    nar = ctx.state["nar"]
    tickets = [s for s in nar.suspects if s.decision == "ticket"]
    evidence = [_grade_engine_evidence(e.id, e.summary, e.source) for s in tickets for e in s.evidence]
    for s in tickets:
        ctx.emit("work_item", party=s.sid, party_name=s.name, message=s.evidence[-1].summary if s.evidence else s.reason)
    return ActionResult(
        output={"work_items": [{"team": s.name, "sid": s.sid, "reason": s.reason} for s in tickets]},
        evidence=evidence or [{"id": "no-tickets", "kind": "work_item", "grade": "missing", "text": "No internal team implicated"}],
        score=max((s.prior for s in tickets), default=0.0),
        rank=sorted(({"id": s.sid, "label": s.name, "score": round(s.prior, 2)} for s in tickets), key=lambda r: -r["score"]),
        rationale=f"{len(tickets)} internal work items raised; internal teams get a ticket, never a call.")


@action("penalty_exposure")
async def penalty_exposure(ctx: RunContext, inputs: dict) -> ActionResult:
    """Contract penalties linked to the delay events behind the late delivery (the K-210 story)."""
    inv = ctx.state["inv"]
    events = inv.get("delay_events") or []
    total = sum(e.get("penalty_eur") or 0 for e in events)
    evidence = [{"id": e.get("code") or e.get("sid"), "kind": "alarm", "grade": "system_record", "required": True,
                 "text": f"{e.get('name')}: {e.get('cause')}. Work order {e.get('work_order')} deferred {e.get('deferrals')} times; "
                         f"{e.get('orders')} orders, {eur(e.get('penalty_eur'))} penalties"} for e in events]
    if not events:
        evidence = [{"id": "no-delay-event", "kind": "alarm", "grade": "missing", "required": True,
                     "text": "No plant event linked to this delivery"}]
    lead = events[0] if events else {}
    return ActionResult(
        output={"penalty_eur": total, "orders": sum(e.get("orders") or 0 for e in events),
                "customers": sum(e.get("customers") or 0 for e in events), "cause": lead.get("cause"),
                "equipment": lead.get("equipment")},
        evidence=evidence, score=1.0 if events else 0.0,
        rationale=(f"{lead.get('equipment')} tripped ({lead.get('cause')}); {eur(total)} in penalties across "
                   f"{lead.get('orders')} orders." if events else "No penalty-bearing delay event found."))


@action("human_review")
async def human_review(ctx: RunContext, inputs: dict) -> ActionResult:
    """Gather what earlier steps found into one decision for a person."""
    steps = inputs.get("summarise") or list(ctx.outputs)
    items, evidence = [], []
    for sid in steps:
        r = ctx.results.get(sid)
        if r:
            items.append(f"{sid}: {r.rationale}")
            evidence += r.evidence
    ctx.state["items"] = items
    return ActionResult(output={"items": items}, evidence=evidence, rationale=inputs.get("ask", "Please review and decide."))


@action("write_audit")
async def write_audit(ctx: RunContext, inputs: dict) -> ActionResult:
    inv, nar, s, case = ctx.state["inv"], ctx.state["nar"], ctx.settings, ctx.case
    cp = inv["complaint"]
    scores = ctx.state.get("scores") or []
    claim, lead = ctx.state.get("claim"), ctx.state.get("lead")
    approval = inputs.get("approval_step", "approve_claim")
    decision, by, _ = _decision(ctx, approval)
    items = ctx.state.get("items") or []
    approver = (inv.get("employees") or {}).get(SUPERVISOR_ROLE) or {}
    written: list[str] = []
    if not s.writeback:
        ctx.emit("writeback", written=[], message="Write-back is off (RECOURSE_WRITEBACK=0); nothing written")
    else:
        written = await asyncio.to_thread(write_case, ctx.runner.graph, case.id, cp["code"],
                                          engine.CaseRunner._actions(cp, nar, scores, claim, lead),
                                          engine.CaseRunner._tickets(case, inv, nar, items, approver))
        ctx.emit("writeback", written=written, message=(f"{len(written)} nodes written to TuringDB, pending review"
                                                        if written else "Graph is read-only (fixture); nothing written"))
        if decision in ("approve", "edit", "reject"):
            await asyncio.to_thread(record_review, ctx.runner.graph, case.id, "reject" if decision == "reject" else "approve", by)
    evidence = [{"id": f"run-{ctx.run_id}", "kind": "run_record", "grade": "system_record",
                 "text": f"Every step, score, task and decision of run {ctx.run_id} is stored in data/recourse.db"}]
    evidence += [{"id": w, "kind": "graph_write", "grade": "system_record", "text": f"Written to TuringDB: {w}"} for w in written]
    return ActionResult(output={"written": written, "graph": "live" if getattr(ctx.runner.graph, "live", False) else "fixture",
                                "decision": decision, "by": by},
                        evidence=evidence, score=1.0,
                        rationale=(f"Audit trail written: {len(written)} graph nodes plus the run record."
                                   if written else "Audit trail kept in the run record; the graph was not written."))


# ---------------------------------------------------------------- marketplace (illustrative stub data)

ILLUSTRATIVE = "[illustrative]"
STUB_ORDER = {"order": "ORD-48213", "item": "Ceramic table lamp", "value_gbp": 24.0, "seller": "Copperleaf Home",
              "carrier": "Swiftpost", "lane": "Leeds hub to Bristol", "shipped_on": "2026-11-28",
              "customer_said": "It arrived broken, the box was crushed"}


@action("order_lookup")
async def order_lookup(ctx: RunContext, inputs: dict) -> ActionResult:
    o = {**STUB_ORDER, **(inputs.get("order") or {})}
    ctx.state["order"] = o
    ctx.case.complaint_code = o["order"]
    return ActionResult(
        output={**o, "illustrative": True},
        evidence=[{"id": o["order"], "kind": "order", "grade": "system_record", "required": True,
                   "text": f"{ILLUSTRATIVE} {o['order']}: {o['item']}, GBP {o['value_gbp']:.2f}, sold by {o['seller']}, "
                           f"shipped {o['shipped_on']} by {o['carrier']}"}],
        score=1.0, rationale=f"{ILLUSTRATIVE} Found order {o['order']} shipped by {o['carrier']}.")


@action("order_return_reason")
async def order_return_reason(ctx: RunContext, inputs: dict) -> ActionResult:
    """Only the customer's word so far: verbal evidence, so confidence stays at or below 0.6."""
    o = ctx.state.get("order") or STUB_ORDER
    rank = [{"id": "carrier_damage", "label": f"Damaged in transit ({o['carrier']})", "score": 0.6},
            {"id": "seller_packaging", "label": f"Poor packaging ({o['seller']})", "score": 0.3},
            {"id": "customer_misuse", "label": "Customer misuse", "score": 0.1}]
    return ActionResult(
        output={"likely_cause": rank[0]["id"], "illustrative": True},
        evidence=[{"id": "return-note", "kind": "customer_statement", "grade": "verbal",
                   "text": f"{ILLUSTRATIVE} Customer: \"{o['customer_said']}\""}],
        score=rank[0]["score"], rank=rank,
        rationale=f"{ILLUSTRATIVE} The customer's words point at transit damage, but nothing written backs it yet.")


@action("order_carrier_scans")
async def order_carrier_scans(ctx: RunContext, inputs: dict) -> ActionResult:
    o = ctx.state.get("order") or STUB_ORDER
    return ActionResult(
        output={"exception": "DMG", "hub": "Leeds hub", "illustrative": True},
        evidence=[{"id": "scan-DMG", "kind": "carrier_scan", "grade": "system_record",
                   "text": f"{ILLUSTRATIVE} {o['carrier']} scan at Leeds hub, exception DMG (parcel crushed)"}],
        score=0.85, rationale=f"{ILLUSTRATIVE} {o['carrier']}'s own scans record damage at its Leeds hub.")


@action("order_group_by_cause")
async def order_group_by_cause(ctx: RunContext, inputs: dict) -> ActionResult:
    o = ctx.state.get("order") or STUB_ORDER
    n, total = 412, 9870.0
    ctx.state["group"] = {"returns": n, "total_gbp": total}
    return ActionResult(
        output={"returns": n, "total_gbp": total, "lane": o["lane"], "illustrative": True},
        evidence=[{"id": "group-lane", "kind": "returns_report", "grade": "system_record",
                   "text": f"{ILLUSTRATIVE} {n} returns on {o['lane']} with exception DMG in the same 2 weeks, GBP {total:,.0f}"}],
        score=0.9, rank=[{"id": o["carrier"], "label": o["carrier"], "score": 0.9},
                         {"id": o["seller"], "label": o["seller"], "score": 0.1}],
        rationale=f"{ILLUSTRATIVE} One GBP {o['value_gbp']:.0f} return is part of {n} on the same lane: GBP {total:,.0f} together.")


@action("order_file_recovery")
async def order_file_recovery(ctx: RunContext, inputs: dict) -> ActionResult:
    o, g = ctx.state.get("order") or STUB_ORDER, ctx.state.get("group") or {"returns": 1, "total_gbp": STUB_ORDER["value_gbp"]}
    decision, by, res = _decision(ctx, inputs.get("approval_step", "approve_recovery"))
    amount = float((res.get("edits") or {}).get("amount_gbp", g["total_gbp"]))
    text = (f"{ILLUSTRATIVE} To {o['carrier']}: claim for {g['returns']} parcels damaged on {o['lane']} "
            f"(scan exception DMG), GBP {amount:,.2f}. Approved by {by}.")
    return ActionResult(output={"claim_text": text, "amount_gbp": amount, "counterparty": o["carrier"], "illustrative": True},
                        evidence=[{"id": "approval", "kind": "approval", "grade": "system_record", "text": f"{decision} by {by}"}],
                        score=1.0, rationale=f"{ILLUSTRATIVE} Recovery claim of GBP {amount:,.2f} drafted against {o['carrier']}.")


# ---------------------------------------------------------------- phone-verified claim

GIST = {("incident", True): "confirmed a process upset", ("incident", False): "reported no process upset",
        ("seals", True): "seals intact", ("seals", False): "seals broken"}


def verified_answer(ctx: RunContext, role: str, qid: str) -> bool | None:
    """confirms of the first party of this role, or None. Channels only keep answers from verified people."""
    for sid, resp in (ctx.state.get("responses") or {}).items():
        if sid.startswith(role + ":") and qid in resp.answers and resp.answers[qid].confirms is not None:
            return bool(resp.answers[qid].confirms)
    return None


def phone_rules(incident: bool | None, seals: bool | None) -> tuple[str, str | None, list[str]]:
    """The bridge's decide() rules: (finding, who is at fault, next actions). Unanswered never counts as cleared."""
    if incident is None and seals is None:
        return "Not proven: nobody verified answered.", None, ["Retry both parties by email", "Escalate to the quality lead"]
    if incident and seals is not False:
        finding = ("Supplier at fault: Halvard confirmed an upset and the seals were intact, so transport is cleared."
                   if seals else "Likely supplier: Halvard confirmed an upset; transport not yet confirmed.")
        return finding, "supplier", ["Recovery claim against the supplier", "Supplier corrective action request (8D)"]
    if incident and seals is False:
        return ("Shared: the supplier confirmed an upset and the seals were broken.", "supplier",
                ["Claims against both, pending a lab retest of retained samples"])
    if seals is False:
        return ("Haulier at fault: the seals were broken and the supplier reports no upset.", "carrier",
                ["Transport claim against the haulier", "Request seal and cleaning records"])
    return ("Not proven: no upset reported and the seals were intact.", None,
            ["Do not claim: retest retained samples and request certificates"])


@action("decide")
async def decide(ctx: RunContext, inputs: dict) -> ActionResult:
    """Rules over the verified call answers, then the engine's fault scores and claim pricing, for ONE approval."""
    incident, seals = verified_answer(ctx, "supplier", "incident"), verified_answer(ctx, "carrier", "seals")
    finding, at_fault, next_actions = phone_rules(incident, seals)
    ctx.emit("call_live", message=f"All answers in — checking. {finding}")
    scored = await score_fault(ctx, {})  # emits `scores` for the dashboard
    scores = ctx.state.get("scores") or []
    external = max((f for f in scores if at_fault and f.party_sid.startswith(at_fault + ":") and f.share > 0),
                   key=lambda f: f.share, default=None)
    ctx.state["external"] = external
    claim_line = ""
    if external:
        proposal = await propose_claim(ctx, {})
        claim_line = next((i for i in proposal.output.get("items", []) if i.startswith("Claim")),
                          f"Claim {eur(proposal.output.get('amount_eur'))} against {proposal.output.get('counterparty')}")
    else:
        ctx.state["claim"] = None
    evidence = []
    for resp in (ctx.state.get("responses") or {}).values():
        evidence += [_grade_engine_evidence(e.id, e.summary, e.source) for e in resp.evidence]
    for role, qid, val in (("supplier", "incident", incident), ("carrier", "seals", seals)):
        if val is None:
            evidence.append({"id": f"M-{role}-{qid}", "kind": "call_answer", "grade": "missing",
                             "text": f"No verified answer from the {role} on {qid}"})
    from .confidence import step_confidence  # local: confidence imports nothing from here
    conf = step_confidence(evidence)
    threshold = float(inputs.get("threshold", 0.8))
    words = [GIST[(q, v)] for q, v in (("incident", incident), ("seals", seals)) if v is not None]
    items = [f"Confidence {conf:.2f} < {threshold:.2f}: answers are verbal only — approve to proceed",
             f"Finding: {finding}" + (f" ({', '.join(words)})" if words else "")]
    items += ([claim_line] if claim_line else []) + [f"Next: {a}" for a in next_actions]
    ctx.state["items"] = items
    claim = ctx.state.get("claim")
    return ActionResult(
        output={"finding": finding, "at_fault": at_fault, "incident": incident, "seals_intact": seals,
                "actions": next_actions, "items": items,
                "claim_eur": claim.amount_eur if claim else None, "counterparty": claim.counterparty if claim else None},
        evidence=evidence, score=scored.score, rank=scored.rank,
        rationale=finding + (f" Proposed: {claim_line}." if claim_line else ""))
