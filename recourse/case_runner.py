"""One case from trigger to audit trail:
trace -> narrow -> contact in parallel -> score -> approve -> claim -> write back."""
from __future__ import annotations

import asyncio
import re
import uuid
from pathlib import Path
from typing import Any

import yaml

from .calls import CallRegistry
from .channels.polyai_phone import PolyPhoneChannel
from .channels.polyai_voice import PolyVoiceChannel
from .channels.simulated import SimulatedChannel
from .claims import draft_claim, draft_notices, eur
from .config import ROOT, Settings
from .events import CaseEvents
from .goals import build_goal
from .llm import LLM
from .models import Party, PartyResponse, to_dict
from .narrowing import narrow, not_contacted_summary
from .scoring import call_evidence, needs_human, score
from .writeback import record_review, write_case

STEP_DELAY_S = 0.6  # lets the dashboard draw the trace hop by hop


def load_parties(path: Path = ROOT / "data" / "parties.yaml") -> dict[str, Party]:
    data = yaml.safe_load(path.read_text()) or []
    fields = Party.__dataclass_fields__
    return {d["sid"]: Party(**{k: v for k, v in d.items() if k in fields}) for d in data}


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


class CaseRunner:
    def __init__(self, settings: Settings, graph, notifier=None):
        self.settings = settings
        self.graph = graph
        self.llm = LLM(settings)
        self.cases: dict[str, Case] = {}
        self.latest: str | None = None
        self.calls = CallRegistry()
        self.notifier = notifier  # Slack bot, optional: async request_approval(case, items)

    def start(self, complaint_code: str, trigger: str = "dashboard", trigger_text: str = "") -> Case:
        case = Case(complaint_code, trigger, trigger_text)
        self.cases[case.id] = case
        self.latest = case.id
        case.task = asyncio.create_task(self._run_safe(case))
        return case

    async def resolve_complaint(self, *spoken: str) -> str:
        """Map what a caller said (complaint code, delivery number, customer name) to a complaint in the graph."""
        text = " ".join(x for x in spoken if x)
        flat = re.sub(r"[^A-Z0-9]", "", text.upper())
        if m := re.search(r"CP(\d{3,5})", flat):
            return f"CP-{m.group(1)}"
        delivery = f"DL-{m.group(1)}" if (m := re.search(r"DL(\d{4,7})", flat)) else ""
        finder = getattr(self.graph, "find_complaint", None)
        if finder:
            try:
                found = await asyncio.to_thread(finder, delivery, text)
                if found:
                    return found
            except Exception as exc:  # noqa: BLE001
                print(f"[graph] complaint lookup failed: {exc}")
        return self.settings.default_complaint

    def approve(self, case_id: str, decision: str, by: str = "dashboard") -> bool:
        case = self.cases.get(case_id)
        if not case or not case.decision or case.decision.done():
            return False
        case.decision.set_result((decision, by))
        return True

    def channel_for(self, party: Party, case: Case):
        if self.settings.voice_party == party.sid or party.channel == "polyai_voice":
            return PolyVoiceChannel(self.settings)
        if party.channel == "polyai_phone":
            return PolyPhoneChannel(self.settings, self.calls, case.id)
        return SimulatedChannel(self.settings, self.llm)

    async def _contact(self, case: Case, party: Party, goal) -> PartyResponse:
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
        cp, path = inv["complaint"], inv["path"]
        emit("trace_source", message=f"Graph source: {inv.get('source')}")
        failed = [r for r in path if r.get("result") == "fail"]
        first = failed[0] if failed else path[0]
        hops = [
            ("Complaint", cp["code"], f"{cp['customer']} ({cp['country']}): {cp['text']}", cp["sid"]),
            ("Delivery", cp["shipment"], f"Shipped {cp['shipped_on']} by {cp['carrier']}", cp["shipment_sid"]),
            ("Finished lot", first["lot"], f"{len({r['lot'] for r in path})} lots on this delivery", first["lot_sid"]),
            ("Ethylene oxide lot", first["eo_lot"], f"Selectivity {first.get('eo_selectivity')}%", None),
            ("Raw ethylene lot", first["raw_lot"], f"Acetylene {first.get('value')} {first.get('unit')}: {first.get('result')}", first["raw_sid"]),
            ("Supplier site", first["site"], first.get("incident") or first.get("site_kind", ""), first["site_sid"]),
            ("Supplier", first["supplier"], first.get("supplier_country", ""), first["supplier_sid"]),
        ]
        for label, code, detail, sid in hops:
            emit("trace_hop", label=label, code=code, detail=detail, sid=sid)
            await asyncio.sleep(STEP_DELAY_S)
        r = inv.get("radius", {})
        emit("radius", **r, message=(f"{r.get('raw_lots')} raw lots ({r.get('raw_tonnes', 0):,.0f} t) -> {r.get('eo_lots')} EO lots -> "
                                     f"{r.get('finished_lots')} finished lots -> {r.get('shipments')} deliveries -> "
                                     f"{r.get('customers')} customers in {r.get('countries')} countries, "
                                     f"{eur(r.get('invoiced_eur') or 0)} invoiced"))

        # 2. Narrow: who can the graph not clear?
        suspects = narrow(inv)
        emit("suspects", suspects=[to_dict(x) for x in suspects], message=not_contacted_summary(inv, suspects))

        # 3. Contact the shortlist in parallel
        overlay = load_parties()
        parties: list[Party] = []
        for sp in suspects:
            if sp.decision not in ("contact", "contain"):
                continue
            p = overlay.get(sp.sid) or Party(sid=sp.sid, role=sp.role, name=sp.name,
                                             persona=f"You work at {sp.name}. Answer plainly and briefly.")
            p.reason = sp.reason
            if sp.sid in s.phones:  # a judge plays this party on their own phone
                p.phone, p.channel = s.phones[sp.sid], "polyai_phone"
            parties.append(p)
        goals = {p.sid: build_goal(p, inv, s.company) for p in parties}
        results = await asyncio.gather(*(self._contact(case, p, goals[p.sid]) for p in parties))
        responses = {resp.party_sid: resp for resp in results}

        # 4. Score
        scores = score(suspects, responses)
        evidence = {e.id: to_dict(e) for sp in suspects for e in sp.evidence}
        evidence.update({e.id: to_dict(e) for resp in results for e in resp.evidence})
        emit("scores", scores=[to_dict(f) for f in scores], evidence=evidence)

        # 5. Claim and notices
        supplier_score = next((f for f in scores if f.party_sid.startswith("supplier:")), None)
        claim = None
        if supplier_score and supplier_score.share > 0:
            sp_party = overlay.get(supplier_score.party_sid) or Party(supplier_score.party_sid, "supplier", supplier_score.party_name)
            claim = draft_claim(inv, sp_party, supplier_score, responses.get(sp_party.sid), s.company)
            emit("claim_drafted", claim=to_dict(claim),
                 message=f"{eur(claim.amount_eur)} against {claim.counterparty}, reply by {claim.deadline}")
        notices = draft_notices(inv, responses, parties, s.company)
        emit("notices_drafted", notices=notices, message=f"{len(notices)} customer notices drafted")

        # 6. Audit trail (pending review) and the approval gate
        review = [f for f in scores if needs_human(f, s.auto_approve_confidence)]
        items = [f"Claim {eur(claim.amount_eur)} against {claim.counterparty}"] if claim and claim.amount_eur >= s.auto_approve_max_eur else []
        items += [f"{f.party_name}: {f.share:.0%} fault at confidence {f.confidence:.2f}" for f in review]
        actions = [{"kind": "trace", "summary": f"Traced {cp['code']} to {first['supplier']} raw lots that failed incoming tests",
                    "outcome": "trace complete", "confidence": 0.95, "cite_label": "Supplier", "cite_sid": first["supplier_sid"]}]
        for f in scores:
            if f.party_sid in ("unknown",) or f.party_sid.startswith(("internal:", "customer:")):
                continue
            label = "Supplier" if f.party_sid.startswith("supplier:") else "Carrier"
            actions.append({"kind": "score", "summary": f"{f.party_name}: {f.share:.0%} fault. {f.rationale}",
                            "outcome": "fault scored", "confidence": f.confidence, "cite_label": label, "cite_sid": f.party_sid})
        if claim:
            actions.append({"kind": "claim", "summary": f"Drafted claim of {eur(claim.amount_eur)} against {claim.counterparty}",
                            "outcome": "claim drafted", "confidence": supplier_score.confidence,
                            "cite_label": "Supplier", "cite_sid": claim.counterparty_sid})
        approver = inv.get("supervisor") or {}
        try:
            written = await asyncio.to_thread(write_case, self.graph, case.id, cp["code"], actions, approver.get("sid"),
                                              f"Approve Recourse case {case.id}: " + "; ".join(items or ["no items"]))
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
            except asyncio.TimeoutError:
                decision, by = "timeout", "nobody"
        emit("approval_decided", decision=decision, by=by, message=f"{decision} by {by}")
        if claim:
            claim.status = "approved" if decision == "approve" else "on hold"
        if decision in ("approve", "reject"):
            try:
                await asyncio.to_thread(record_review, self.graph, case.id, decision, by)
            except Exception as exc:  # noqa: BLE001
                emit("writeback_failed", message=str(exc))

        case.status = "closed"
        case.result = {"claim": to_dict(claim) if claim else None, "scores": [to_dict(f) for f in scores], "notices": notices}
        emit("case_closed", message=(f"Claim {claim.status}: {eur(claim.amount_eur)} against {claim.counterparty}"
                                     if claim else "No claim"), result=case.result)
