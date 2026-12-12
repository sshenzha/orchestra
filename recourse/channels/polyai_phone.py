"""Real outbound phone call: PolyAI's hosted agent rings the party, and the answers come back to us.

Dialling uses the Agents API (docs.poly.ai/api-reference/agents/endpoint/outbound-calls):
POST {base}/v1/agents/{agent_id}/telephony/outbound-calls, header X-API-KEY, body
{toNumber, environment, metadata}; the reply carries callSid; poll .../{callSid}/status?environment=
for QUEUED, CALLING, SUCCESS or FAILURE. The legacy Outbound Calling API (X-PolyAi-Auth-Token,
/v1/outbound-calling) is used only when POLYAI_OUTBOUND_TOKEN is set and POLY_AGENT_ID is not.

Neither API returns what was said. The hosted agent (set up from polyai/README.md) fetches its
questions from GET /api/polyai/brief and posts each answer to /api/polyai/answer, which resolves
the PhoneCall this channel waits on. Outbound calling must be enabled by PolyAI for the project.
"""
from __future__ import annotations

import asyncio
import re

from ..calls import CallRegistry, PhoneCall, mask
from ..config import Settings
from ..models import CallGoal, Party, PartyResponse, now_iso
from .base import Emit
from .polyai_realtime import PolyError

ANSWERED_GRACE_S = 20  # all questions answered but the agent never called end_call


class PolyPhoneChannel:
    name = "polyai_phone"

    def __init__(self, settings: Settings, calls: CallRegistry, case_id: str):
        self.settings, self.calls, self.case_id = settings, calls, case_id

    @property
    def timeout_s(self) -> float:
        return self.settings.phone_call_timeout_s

    async def contact(self, party: Party, goal: CallGoal, emit: Emit) -> PartyResponse:
        import httpx

        number = (party.phone or "").replace(" ", "")
        if not re.fullmatch(r"\+\d{8,15}", number):
            raise PolyError(f"no phone number for {party.sid}; add it to RECOURSE_PHONES in .env")
        call = self.calls.open(self.case_id, party, goal, emit, number)
        try:
            async with httpx.AsyncClient(timeout=15) as http:
                poll = await self._dial(http, call)
                await self._wait(call, poll, emit)
        finally:
            self.calls.close(call)
        if not call.answers:
            raise PolyError("the call ended before any answer came back")
        return PartyResponse(party_sid=party.sid, status="completed", channel_used=self.name, answers=call.answers,
                             transcript=call.transcript, summary=call.summary or "Phone call completed.",
                             ended_at=now_iso())

    async def _dial(self, http, call: PhoneCall):
        """Start the call; returns an async status poller, or None in dry run."""
        s = self.settings
        ev = dict(party=call.party.sid, party_name=call.party.name)
        if s.phone_dry_run:
            call.emit("call_dialling", **ev, message=f"Dry run: pretending to ring {mask(call.number)} (call {call.id})")
            return None
        # Metadata reaches the agent as SIP headers, so keep it to short plain strings.
        metadata = {"recourse_call_id": call.id, "case_id": call.case_id, "party_name": call.party.name}
        if s.poly_agent_id and s.poly_agents_api_key:
            url = f"{s.poly_api_base.rstrip('/')}/v1/agents/{s.poly_agent_id}/telephony/outbound-calls"
            headers = {"X-API-KEY": s.poly_agents_api_key}
            r = await http.post(url, headers=headers,
                                json={"toNumber": call.number, "environment": s.poly_environment, "metadata": metadata})
            _raise_for(r)
            sid = r.json().get("callSid")

            async def poll():
                g = await http.get(f"{url}/{sid}/status", headers=headers, params={"environment": s.poly_environment})
                d = g.json()
                return str(d.get("status", "")).lower(), d.get("reason") or ""
        elif s.poly_outbound_token:
            base = s.poly_outbound_host.rstrip("/")
            headers = {"X-PolyAi-Auth-Token": s.poly_outbound_token}
            r = await http.post(f"{base}/v1/outbound-calling", headers=headers,
                                json={"to_number": call.number, "metadata": metadata})
            _raise_for(r)
            sid = r.json().get("call_sid")

            async def poll():
                g = await http.get(f"{base}/v1/outbound-calling/{sid}/status", headers=headers)
                return str(g.json().get("status", "")).lower(), ""
        else:
            raise PolyError("outbound calling is not set up: put POLY_AGENT_ID in .env")
        call.emit("call_dialling", **ev, message=f"Ringing {call.party.name} on {mask(call.number)}")
        return poll

    async def _wait(self, call: PhoneCall, poll, emit: Emit) -> None:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.timeout_s
        last_status, answered_at = None, None
        while loop.time() < deadline:
            try:
                await asyncio.wait_for(call.ended.wait(), 3)
                return
            except asyncio.TimeoutError:
                pass
            if poll:
                try:
                    status, reason = await poll()
                except Exception:  # noqa: BLE001  a status hiccup must not end a live call
                    status, reason = last_status, ""
                if status and status != last_status:
                    last_status = status
                    emit("call_status", party=call.party.sid, party_name=call.party.name, status=status, message=status)
                if status == "failure":
                    if call.answers:
                        return
                    raise PolyError(f"PolyAI could not complete the call{': ' + reason if reason else ''}")
            if not call.remaining():
                answered_at = answered_at or loop.time()
                if loop.time() - answered_at > ANSWERED_GRACE_S:
                    return
        emit("channel_warning", party=call.party.sid, party_name=call.party.name,
             message=f"No end of call after {self.timeout_s:.0f} s; moving on with {len(call.answers)} answers")


def _raise_for(r) -> None:
    if r.status_code < 400:
        return
    try:
        body = r.json()
        detail = body.get("error_message") or body.get("error") or body
    except ValueError:
        detail = r.text[:200]
    raise PolyError(f"PolyAI refused the call ({r.status_code}): {detail}")
