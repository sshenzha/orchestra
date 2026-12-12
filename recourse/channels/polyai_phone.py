"""Real outbound phone call through PolyAI's Outbound Calling API.

Per docs.poly.ai/voice-channel/numbers/outbound-calling: POST {host}/v1/outbound-calling with
header X-PolyAi-Auth-Token and body {to_number (E.164), metadata}; the response carries a
call_sid; poll GET /v1/outbound-calling/{call_sid}/status (queued, calling, success, failure).
Status is kept for about 2 hours.

Not self-serve: PolyAI must enable outbound calling for your project, give you a number and
the token, and the agent that answers is the one built in Agent Studio. The API returns
status only, not answers, so the transcript is read in Agent Studio. Ask Sammy before using it.
"""
from __future__ import annotations

import asyncio

from ..config import Settings
from ..models import CallGoal, Party, PartyResponse, Turn, now_iso
from .base import Emit
from .polyai_realtime import PolyError


class PolyPhoneChannel:
    name = "polyai_phone"

    def __init__(self, settings: Settings):
        self.settings = settings

    async def contact(self, party: Party, goal: CallGoal, emit: Emit) -> PartyResponse:
        import httpx

        if not (self.settings.poly_outbound_token and party.phone and party.phone.startswith("+") and "..." not in party.phone):
            raise PolyError("outbound calling needs POLYAI_OUTBOUND_TOKEN and a full E.164 phone number in parties.yaml")
        headers = {"X-PolyAi-Auth-Token": self.settings.poly_outbound_token, "Content-Type": "application/json"}
        metadata = {"party_name": party.name, "purpose": goal.purpose, "opening": goal.opening,
                    **{f"q_{q.id}": q.text for q in goal.questions}}
        base = self.settings.poly_outbound_host.rstrip("/")
        async with httpx.AsyncClient(timeout=15) as http:
            r = await http.post(f"{base}/v1/outbound-calling", headers=headers,
                                json={"to_number": party.phone, "metadata": metadata})
            r.raise_for_status()
            call_sid = r.json().get("call_sid")
            emit("call_dialling", party=party.sid, party_name=party.name, message=f"Dialling {party.phone} (call {call_sid})")
            status = "queued"
            deadline = asyncio.get_running_loop().time() + self.settings.call_timeout_s
            while status in ("queued", "calling") and asyncio.get_running_loop().time() < deadline:
                await asyncio.sleep(3)
                s = await http.get(f"{base}/v1/outbound-calling/{call_sid}/status", headers=headers)
                status = s.json().get("status", status)
                emit("call_status", party=party.sid, party_name=party.name, message=status)
        return PartyResponse(party_sid=party.sid, status="completed" if status == "success" else "no_answer",
                             channel_used=self.name, transcript=[Turn("agent", f"Phone call {call_sid}: {status}")],
                             summary="Answers are in PolyAI Agent Studio for this call.", ended_at=now_iso())
