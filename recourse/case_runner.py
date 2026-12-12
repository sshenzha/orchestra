"""One case from trigger to audit trail:
trace -> narrow -> contact in parallel -> score -> approve -> claim -> write back."""
from __future__ import annotations

import asyncio
import os
import re
import uuid
from collections import OrderedDict
from typing import Any

from .calls import CallRegistry
from .channels.base import PartyChannel
from .channels.polyai_phone import PolyPhoneChannel
from .channels.polyai_voice import PolyVoiceChannel
from .channels.simulated import SimulatedChannel
from .channels.twilio import TwilioChannel
from .followups import decide_next
from .claims import draft_claim, draft_notices
from .config import Settings
from .events import CaseEvents
from .goals import build_goal
from .graph import SUPERVISOR_ROLE, TEAMS
from .llm import LLM
from .models import CallGoal, FaultScore, Party, PartyResponse, to_dict
from .narrowing import Narrowing, eur, narrow
from .parties import build_party, contract_for, route
from .scoring import call_evidence, needs_human, score
from .writeback import record_review, write_case

STEP_DELAY_S = float(os.environ.get("STEP_DELAY_S", "0.6"))  # lets the dashboard draw the trace hop by hop
MAX_CASES = 50  # finished cases kept in memory for the dashboard


class Case:
    def __init__(self, complaint_code: str, trigger: str, trigger_text: str = ""):
        self.id = uuid.uuid4().hex[:6]
        self.complaint_code = complaint_code
        self.trigger = trigger
        self.trigger_text = trigger_text
        self.events = CaseEvents(self.id)
        self.status = "running"
        self.decision: asyncio.Future | None = None
        self.result: dict[str, Any] = {}
        self.task: asyncio.Task | None = None


class CaseRunner:
    def __init__(self, settings: Settings, graph, notifier=None):
        self.settings = settings
        self.graph = graph
        self.llm = LLM(settings)
        self.cases: OrderedDict[str, Case] = OrderedDict()
        self.latest: str | None = None
        self.calls = CallRegistry()
        self.notifier = notifier  # Slack bot, optional: async request_approval(case, items, claim)

    def start(self, complaint_code: str, trigger: str = "dashboard", trigger_text: str = "") -> Case:
        case = Case(complaint_code, trigger, trigger_text)
        self.cases[case.id] = case
        self.latest = case.id
        self._forget_old_cases()
        case.task = asyncio.create_task(self._run_safe(case))
        return case

    def _forget_old_cases(self) -> None:
        done = [cid for cid, c in self.cases.items() if c.status != "running"]
        for cid in done[: max(0, len(self.cases) - MAX_CASES)]:
            del self.cases[cid]

    async def resolve_complaint(self, *spoken: str, fallback: bool = True) -> str | None:
        """Map what a caller or Slack user said (complaint code, delivery number, customer name) to a complaint.
        Nothing recognised: the default complaint, or None when fallback is False (Slack then shows help)."""
        text = " ".join(x for x in spoken if x)
        flat = re.sub(r"[^A-Z0-9]", "", text.upper())
        if m := re.search(r"CP(\d{3,5})", flat):
            return f"CP-{m.group(1)}"
        delivery = f"DL-{m.group(1)}" if (m := re.search(r"DL(\d{4,7})", flat)) else ""
        try:
            found = await asyncio.to_thread(self.graph.find_complaint, delivery, text)
            if found:
                return found
        except Exception as exc:  # noqa: BLE001
            print(f"[graph] complaint lookup failed: {exc}")
        return self.settings.default_complaint if fallback else None

    def approve(self, case_id: str, decision: str, by: str = "dashboard") -> bool:
        case = self.cases.get(case_id)
        if not case or not case.decision or case.decision.done():
            return False
        case.decision.set_result((decision, by))
        return True

    def channel_for(self, party: Party, case: Case) -> PartyChannel:
        if party.channel == "polyai_voice":
            return PolyVoiceChannel(self.settings)
        if party.channel == "polyai_phone":
            return PolyPhoneChannel(self.settings, self.calls, case.id)
        if party.channel == "twilio":
            return TwilioChannel(self.settings, case.id)
        return SimulatedChannel(self.settings, self.llm)

    async def _contact(self, case: Case, party: Party, goal: CallGoal) -> PartyResponse:
        emit = case.events.emit
        primary = self.channel_for(party, case)
        emit("call_started", party=party.sid, party_name=party.name, channel=primary.name, reason=party.reason,
             questions=[q.text for q in goal.questions])
        timeout = getattr(primary, "timeout_s", self.settings.call_timeout_s) + 30
        try:
            resp = await asyncio.wait_for(primary.contact(party, goal, emit), timeout)
        except Exception as exc:  # noqa: BLE001
            if isinstance(primary, SimulatedChannel):
                resp = PartyResponse(party_sid=party.sid, status="failed", channel_used=primary.name, summary=str(exc))
            else:
                emit("channel_fallback", party=party.sid, party_name=party.name,
                     message=f"{primary.name} failed ({exc or type(exc).__name__}); simulating this party instead")
                resp = await SimulatedChannel(self.settings, self.llm).contact(party, goal, emit)
        call_evidence(resp, party.name)
        emit("call_ended", party=party.sid, party_name=party.name, status=resp.status, channel=resp.channel_used,
             summary=resp.summary, answers={k: to_dict(v) for k, v in resp.answers.items()},
             evidence=[to_dict(e) for e in resp.evidence])
        return resp

    async def _run_safe(self, case: Case) -> None:
        try:
            await self.run(case)
        except Exception as exc:  # noqa: BLE001
            case.status = "error"
            case.events.emit("case_error", message=f"{type(exc).__name__}: {exc}")
            raise

    async def run(self, case: Case) -> None:
        emit = case.events.emit
        s = self.settings
        said = f': "{case.trigger_text}"' if case.trigger_text else ""
        emit("case_started", message=f"Complaint {case.complaint_code} received via {case.trigger}{said}")

        # 1. Trace
        inv = await asyncio.to_thread(self.graph.investigate, case.complaint_code)
        cp = inv["complaint"]
        nar = narrow(inv)
        emit("trace_source", message=f"Graph source: {inv.get('source')}")
        emit("classified", category=nar.category, label=nar.label, message=f"Complaint type: {nar.label}")
        for hop in nar.hops:
            emit("trace_hop", **hop)
            await asyncio.sleep(STEP_DELAY_S)
        emit("radius", **nar.radius)

        # 2. Narrow: who can the graph not clear?
        emit("suspects", suspects=[to_dict(x) for x in nar.suspects], message=nar.not_called)

        # 3. Contact the shortlist in parallel
        goals: dict[str, CallGoal] = {}
        parties: list[Party] = []
        for sp in nar.to_call:
            goal = build_goal(sp, inv, nar.category, s.company)
            goals[sp.sid] = goal
            parties.append(build_party(sp, goal, nar.category))
        route(parties, s)
        results = await asyncio.gather(*(self._contact(case, p, goals[p.sid]) for p in parties))
        if not parties:
            emit("no_calls", message="The records explain this complaint, so nobody is called.")
        responses = {resp.party_sid: resp for resp in results}

        # 4. Score
        scores = score(nar.suspects, responses, goals)
        evidence = {e.id: to_dict(e) for sp in nar.suspects for e in sp.evidence}
        evidence.update({e.id: to_dict(e) for resp in results for e in resp.evidence})
        emit("scores", scores=[to_dict(f) for f in scores], evidence=evidence)

        # 5. Claim against the outside party with the largest share, and the notices
        lead = max((f for f in scores if f.party_sid != "unknown" and f.share > 0), key=lambda f: f.share, default=None)
        external = max((f for f in scores if f.party_sid.startswith(("supplier:", "carrier:")) and f.share > 0),
                       key=lambda f: f.share, default=None)
        claim = None
        if external:
            role = external.party_sid.split(":", 1)[0]
            party = next((p for p in parties if p.sid == external.party_sid), None) or Party(
                external.party_sid, role, external.party_name, contract=contract_for(external.party_sid, role))
            claim = draft_claim(inv, nar, party, external, responses.get(party.sid), s.company)
            emit("claim_drafted", claim=to_dict(claim),
                 message=f"{eur(claim.amount_eur)} against {claim.counterparty}, reply by {claim.deadline}")
        elif lead:
            emit("no_claim", message=f"No recovery claim: the fault lies with {lead.party_name}, inside {s.company}.")
        notices = draft_notices(inv, nar, responses, parties, lead, s.company)
        emit("notices_drafted", notices=notices, message=f"{len(notices)} customer notices drafted")

        # 5b. What the providers said decides the next steps: follow-up tasks for named teams, then the decision
        nxt = decide_next(nar, responses, claim, inv.get("employees") or {}, s.company)
        if nxt:
            emit("follow_ups", tasks=nxt["tasks"], message=f"{len(nxt['tasks'])} follow-up tasks opened")
            emit("decision_made", finding=nxt["finding"], action=nxt["action"], message=f"{nxt['finding']} Next: {nxt['action']}.")

        # 6. Audit trail (pending review) and the approval gate
        review = [f for f in scores if needs_human(f, s.auto_approve_confidence)]
        items = [f"Claim {eur(claim.amount_eur)} against {claim.counterparty}"] if claim and claim.amount_eur >= s.auto_approve_max_eur else []
        items += [f"{f.party_name}: {f.share:.0%} fault at confidence {f.confidence:.2f}" for f in review]
        approver = (inv.get("employees") or {}).get(SUPERVISOR_ROLE) or {}
        if not s.writeback:
            emit("writeback", written=[], message="Write-back is off (RECOURSE_WRITEBACK=0); nothing written")
        else:
            try:
                written = await asyncio.to_thread(write_case, self.graph, case.id, cp["code"],
                                                  self._actions(cp, nar, scores, claim, lead),
                                                  self._tickets(case, inv, nar, items, approver))
                emit("writeback", written=written, message=(f"{len(written)} nodes written to TuringDB, pending review"
                                                            if written else "Graph is read-only (fixture); nothing written"))
            except Exception as exc:  # noqa: BLE001
                emit("writeback_failed", message=str(exc))

        decision, by = "approve", "auto"
        if items:
            case.decision = asyncio.get_running_loop().create_future()
            emit("approval_requested", items=items, approver=approver.get("name", "Quality manager"),
                 message="Waiting for a person to approve in Slack or on the dashboard")
            if self.notifier:
                try:
                    await self.notifier.request_approval(case, items, claim)
                except Exception as exc:  # noqa: BLE001
                    emit("slack_failed", message=str(exc))
            try:
                decision, by = await asyncio.wait_for(case.decision, s.approval_timeout_s)
            except TimeoutError:
                decision, by = "timeout", "nobody"
        emit("approval_decided", decision=decision, by=by, message=f"{decision} by {by}")
        if claim:
            claim.status = "approved" if decision == "approve" else "on hold"
        if decision in ("approve", "reject") and s.writeback:
            try:
                await asyncio.to_thread(record_review, self.graph, case.id, decision, by)
            except Exception as exc:  # noqa: BLE001
                emit("writeback_failed", message=str(exc))

        case.status = "closed"
        case.result = {"category": nar.category, "claim": to_dict(claim) if claim else None,
                       "scores": [to_dict(f) for f in scores], "notices": notices}
        closing = (f"Claim {claim.status}: {eur(claim.amount_eur)} against {claim.counterparty}" if claim else
                   f"No claim; work items open for {lead.party_name}" if lead else "No claim")
        emit("case_closed", message=closing, result=case.result)

    @staticmethod
    def _actions(cp: dict, nar: Narrowing, scores: list[FaultScore], claim, lead: FaultScore | None) -> list[dict]:
        found = f"{lead.party_name} ({lead.share:.0%})" if lead else "no party yet"
        actions = [{"kind": "trace", "summary": f"Traced {cp['code']} ({nar.label.lower()}): leading cause {found}",
                    "outcome": "trace complete", "confidence": lead.confidence if lead else 0.5,
                    "cite_sid": lead.party_sid if lead else None}]
        for f in scores:
            if f.party_sid == "unknown" or f.share == 0:
                continue
            actions.append({"kind": "score", "summary": f"{f.party_name}: {f.share:.0%} fault. {f.rationale}",
                            "outcome": "fault scored", "confidence": f.confidence, "cite_sid": f.party_sid})
        if claim:
            actions.append({"kind": "claim", "summary": f"Drafted claim of {eur(claim.amount_eur)} against {claim.counterparty}",
                            "outcome": "claim drafted", "confidence": next(f.confidence for f in scores
                                                                           if f.party_sid == claim.counterparty_sid),
                            "cite_sid": claim.counterparty_sid})
        return actions

    @staticmethod
    def _tickets(case: Case, inv: dict, nar: Narrowing, items: list[str], approver: dict) -> list[dict]:
        employees = inv.get("employees") or {}
        tickets = []
        for sp in nar.suspects:
            if sp.decision == "ticket" and sp.team:
                team = TEAMS[sp.team]
                tickets.append({"sid": f"wi:recourse:{case.id}:{sp.team}", "step": team["step"],
                                "employee_sid": (employees.get(team["role"]) or {}).get("sid"),
                                "name": f"{inv['complaint']['code']}: {sp.evidence[-1].summary}"})
        tickets.append({"sid": f"wi:recourse:{case.id}:approval", "step": "cc_capa", "employee_sid": approver.get("sid"),
                        "name": f"Approve Recourse case {case.id}: " + "; ".join(items or ["no items"])})
        return tickets
