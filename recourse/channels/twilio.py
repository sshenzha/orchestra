"""Real phone call through Twilio and scripts/twilio_bridge.py (docs/live-calls.md).

We ask Twilio to ring the party with the bridge's TwiML URL. The bridge streams the call audio to PolyAI's voice
model and publishes what is said on GET /events. This channel turns that feed into case events as it happens,
uses answers only from a person whose name the bridge verified, and appends every line to data/call_logs/.
"""
from __future__ import annotations

import asyncio
import json
import time

from ..calls import mask
from ..config import ROOT, Settings
from ..models import Answer, CallGoal, Party, PartyResponse, Turn, now_iso
from .base import Emit

# The bridge's questions are written for these two parties, under its own role names.
BRIDGE_ROLE = {"supplier:halvard": "supplier", "carrier:2": "haulier"}
NOT_ANSWERED = {"busy", "failed", "no-answer", "canceled"}
LOG_DIR = ROOT / "data" / "call_logs"


class TwilioError(RuntimeError):
    pass


class CallLog:
    """One JSON line per thing that happened on the call, written as it happens so a crash loses nothing."""

    def __init__(self, case_id: str, party_sid: str):
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        self.path = LOG_DIR / f"{case_id}-{party_sid.replace(':', '_')}.jsonl"

    def write(self, kind: str, **data) -> None:
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"at": now_iso(), "kind": kind, **data}) + "\n")


class TwilioChannel:
    name = "twilio"

    def __init__(self, settings: Settings, case_id: str):
        self.settings, self.case_id = settings, case_id

    @property
    def timeout_s(self) -> float:
        return self.settings.twilio_time_limit_s + 60  # ringing time on top of Twilio's cap on the call itself

    async def contact(self, party: Party, goal: CallGoal, emit: Emit) -> PartyResponse:
        import httpx

        s = self.settings
        role = BRIDGE_ROLE.get(party.sid)
        if not role or not party.phone:
            raise TwilioError(f"no Twilio route for {party.sid}")
        ev = dict(party=party.sid, party_name=party.name)
        log = CallLog(self.case_id, party.sid)
        api = f"{s.twilio_api_base}/2010-04-01/Accounts/{s.twilio_sid}/Calls"
        auth = (s.twilio_sid or "", s.twilio_token or "")

        async with httpx.AsyncClient(timeout=15) as http:
            try:
                (await http.get(f"{s.twilio_bridge_url}/results", timeout=3)).raise_for_status()
            except Exception as exc:  # noqa: BLE001
                raise TwilioError(f"the call bridge is not running at {s.twilio_bridge_url}") from exc
            # Listen before dialling so the greeting is not missed. The bridge replays earlier calls, so skip those.
            since = time.time() - 1
            feed: asyncio.Queue = asyncio.Queue()
            reader = asyncio.create_task(self._listen(role, since, feed))
            call_sid, ended = None, False
            try:
                r = await http.post(f"{api}.json", auth=auth, data={
                    "To": party.phone, "From": s.twilio_from, "Method": "POST",
                    "Url": f"{s.twilio_public_url}/twilio/voice?role={role}", "TimeLimit": str(int(s.twilio_time_limit_s))})
                if r.status_code >= 400:
                    raise TwilioError(f"Twilio refused the call: {r.json().get('message', r.status_code)}")
                call_sid = r.json()["sid"]
                say = f"Ringing {party.name} on {mask(party.phone)} through Twilio"
                emit("call_dialling", **ev, message=say)
                log.write("dialling", party=party.name, number=mask(party.phone), call_sid=call_sid)
                resp = await self._follow(http, api, auth, call_sid, reader, feed, party, emit, log)
                ended = True
                return resp
            finally:
                reader.cancel()
                if call_sid and not ended:  # we gave up waiting: do not leave a phone line open
                    try:
                        await http.post(f"{api}/{call_sid}.json", auth=auth, data={"Status": "completed"}, timeout=5)
                    except Exception:  # noqa: BLE001
                        pass

    async def _listen(self, role: str, since: float, feed: asyncio.Queue) -> None:
        import httpx

        async with httpx.AsyncClient(timeout=None) as http:
            async with http.stream("GET", f"{self.settings.twilio_bridge_url}/events") as r:
                async for line in r.aiter_lines():
                    if line.startswith("data: "):
                        ev = json.loads(line[6:])
                        if ev.get("role") == role and float(ev.get("at", 0)) >= since:
                            await feed.put(ev)

    async def _follow(self, http, api, auth, call_sid, reader, feed, party, emit, log) -> PartyResponse:
        ev = dict(party=party.sid, party_name=party.name)
        transcript: list[Turn] = []
        answers: dict = {}
        connected, verified, status = False, False, ""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.timeout_s
        completed_at = None
        while loop.time() < deadline:
            if reader.done() and reader.exception():
                raise TwilioError(f"lost the call feed: {reader.exception()}")
            try:
                b = await asyncio.wait_for(feed.get(), 2)
            except TimeoutError:
                b = None
            if b is None:
                g = await http.get(f"{api}/{call_sid}.json", auth=auth)
                new = g.json().get("status", "") if g.status_code < 400 else status
                if new != status:
                    status = new
                    emit("call_status", **ev, status=status, message=f"Twilio: {status.replace('-', ' ')}")
                    log.write("status", status=status)
                if status in NOT_ANSWERED and not connected:
                    raise TwilioError(f"{party.name} did not pick up ({status.replace('-', ' ')})")
                if status in NOT_ANSWERED | {"completed"}:
                    completed_at = completed_at or loop.time()
                    if loop.time() - completed_at > 4:  # the bridge's call_ended can trail Twilio's status
                        break
                continue
            kind = b.get("kind")
            if kind == "call_connected":
                connected = True
                emit("call_connected", **ev, message=f"{party.name} picked up")
                log.write("connected")
            elif kind in ("agent_said", "person_said"):
                speaker = "agent" if kind == "agent_said" else "party"
                text = str(b.get("text", "")).strip()
                if text:
                    transcript.append(Turn(speaker, text))
                    emit("turn", **ev, speaker=speaker, text=text)
                    log.write("said", speaker=speaker, text=text)
            elif kind == "identity":
                verified = bool(b.get("verified"))
                said = b.get("said", "")
                msg = (f"Identity verified: the person said their name is {said}" if verified else
                       f"Identity not verified: the person said {said!r}; their answers will not be used")
                emit("call_status", **ev, status="verified" if verified else "not verified", message=msg)
                log.write("identity", said=said, verified=verified)
            elif kind == "answer":
                qid, text, confirms = str(b.get("question_id", "")), str(b.get("answer", "")), b.get("confirms")
                log.write("answer", question_id=qid, answer=text, confirms=confirms, used=verified)
                if verified:
                    answers[qid] = Answer(qid, text, confirms)
                    emit("answer", **ev, question_id=qid, answer=text, confirms=confirms)
                else:
                    emit("channel_warning", **ev, message=f"Answer from an unverified person, not used: {text}")
            elif kind == "call_ended":
                log.write("ended")
                break
        if not connected:
            raise TwilioError(f"{party.name} never connected")
        summary = (f"Live call: {len(answers)} verified answer{'s' if len(answers) != 1 else ''}." if answers else
                   "Live call: no verified answer, so nothing from this call is used.")
        log.write("summary", text=summary, answers={k: vars(a) for k, a in answers.items()})
        return PartyResponse(party_sid=party.sid, status="completed", channel_used=self.name, answers=answers,
                             transcript=transcript, summary=summary, ended_at=now_iso())
