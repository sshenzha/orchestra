"""A conversation where the other party is played by software.

Our side (the caller) is PolyAI Dialog-RSN-1 in text mode when POLY_API_KEY is set, so
PolyAI runs every conversation on screen. The other side is Claude playing the persona
from parties.yaml, or the scripted answers when there is no Anthropic key. If PolyAI
fails mid-call, the call restarts with a scripted caller, so the demo never stalls.
"""
from __future__ import annotations

import asyncio
import os

from ..config import Settings
from ..llm import LLM
from ..models import Answer, CallGoal, Party, PartyResponse, Turn, now_iso
from .base import CALLER_TOOLS, Emit, answers_from_order, caller_instructions, guess_confirms
from .polyai_realtime import PolySession

TURN_DELAY_S = float(os.environ.get("TURN_DELAY_S", "0.8"))
MAX_TURNS = 12
_STOP = {"about", "which", "there", "their", "norvane", "could", "would", "affected", "product"}


# ---------- the other side ----------

class ScriptedResponder:
    def __init__(self, party: Party, goal: CallGoal):
        self.party, self.goal = party, goal
        self.next_q = 0

    async def greet(self) -> str:
        return f"Hello, {self.party.name}, speaking."

    async def reply(self, agent_text: str) -> str:
        if "?" not in agent_text:
            return "Okay, thank you. Goodbye." if self.next_q >= len(self.goal.questions) else "Yes, go ahead."
        q = self._match(agent_text)
        if q is None:  # small talk such as "do you have two minutes?"
            return "Yes, go ahead." if self.next_q < len(self.goal.questions) else "No, that is all. Goodbye."
        return self.party.scripted_answers.get(q.id, "I will need to check and come back to you.")

    def _match(self, text: str):
        """The question with the best word overlap, or None if the text is not one of our questions."""
        low = text.lower()
        if "ai agent" in low:  # the opening line, not a question
            return None
        best, best_hits = None, 0
        for i, q in enumerate(self.goal.questions):
            words = {w.strip("?,.") for w in q.text.lower().split() if len(w) > 4} - _STOP
            hits = sum(w in low for w in words)
            if hits >= max(2, len(words) // 3) and hits > best_hits:
                best, best_hits = i, hits
        if best is None:
            return None
        self.next_q = max(self.next_q, best + 1)
        return self.goal.questions[best]


class PersonaResponder:
    def __init__(self, party: Party, llm: LLM, fallback: ScriptedResponder):
        self.party, self.llm, self.fallback = party, llm, fallback
        self.history: list[dict] = []
        self.system = (f"{party.persona}\nYou are on a phone call. Answer in one or two short spoken sentences. "
                       "Stay in character. Never mention that you are an AI or a simulation.")

    async def greet(self) -> str:
        return await self.fallback.greet()

    async def reply(self, agent_text: str) -> str:
        self.history.append({"role": "user", "content": agent_text})
        text = await self.llm.text(self.system, self.history, max_tokens=150)
        if not text:
            text = await self.fallback.reply(agent_text)
        self.history.append({"role": "assistant", "content": text})
        return text


# ---------- our side ----------

class ScriptedCaller:
    name = "scripted"

    async def run(self, party: Party, goal: CallGoal, responder, emit: Emit, transcript: list[Turn], answers: dict) -> str:
        async def agent(text: str) -> str:
            transcript.append(Turn("agent", text))
            emit("turn", party=party.sid, party_name=party.name, speaker="agent", text=text)
            await asyncio.sleep(TURN_DELAY_S)
            reply = await responder.reply(text)
            transcript.append(Turn("party", reply))
            emit("turn", party=party.sid, party_name=party.name, speaker="party", text=reply)
            await asyncio.sleep(TURN_DELAY_S)
            return reply

        greeting = await responder.greet()
        transcript.append(Turn("party", greeting))
        emit("turn", party=party.sid, party_name=party.name, speaker="party", text=greeting)
        await agent(goal.opening + " Do you have two minutes?")
        for q in goal.questions:
            reply = await agent(q.text)
            answers[q.id] = Answer(q.id, reply, guess_confirms(reply))
            emit("answer", party=party.sid, party_name=party.name, question_id=q.id, answer=reply)
        await agent("Thank you, that is everything I need. A colleague will follow up in writing today. Goodbye.")
        return "Scripted call completed."


class PolyTextCaller:
    name = "polyai"

    def __init__(self, settings: Settings):
        self.settings = settings

    async def run(self, party: Party, goal: CallGoal, responder, emit: Emit, transcript: list[Turn], answers: dict) -> str:
        state = {"ended": False, "summary": ""}

        async def on_tool(name: str, args: dict) -> str:
            if name == "record_answer":
                qid = str(args.get("question_id", ""))
                a = Answer(qid, str(args.get("answer", "")), args.get("confirms"), str(args.get("evidence_offered", "")))
                answers[qid] = a
                emit("answer", party=party.sid, party_name=party.name, question_id=qid, answer=a.answer)
                return '{"ok": true}'
            if name == "end_call":
                state["ended"], state["summary"] = True, str(args.get("summary", ""))
                return '{"ok": true}'
            return '{"error": "unknown tool"}'

        async with PolySession(self.settings.poly_realtime_url, self.settings.poly_api_key,
                               caller_instructions(goal, party, self.settings.company), CALLER_TOOLS, on_tool) as s:
            greeting = await responder.greet()
            transcript.append(Turn("party", greeting))
            emit("turn", party=party.sid, party_name=party.name, speaker="party", text=greeting)
            said = await s.respond(f'(The call connects. They say: "{greeting}")')
            for _ in range(MAX_TURNS):
                if said:
                    transcript.append(Turn("agent", said))
                    emit("turn", party=party.sid, party_name=party.name, speaker="agent", text=said)
                if state["ended"]:
                    break
                await asyncio.sleep(TURN_DELAY_S)
                reply = await responder.reply(said or "Hello?")
                transcript.append(Turn("party", reply))
                emit("turn", party=party.sid, party_name=party.name, speaker="party", text=reply)
                await asyncio.sleep(TURN_DELAY_S)
                said = await s.respond(reply)
        return state["summary"] or "Call completed."


# ---------- the channel ----------

class SimulatedChannel:
    name = "simulated"

    def __init__(self, settings: Settings, llm: LLM):
        self.settings, self.llm = settings, llm

    async def contact(self, party: Party, goal: CallGoal, emit: Emit) -> PartyResponse:
        scripted = ScriptedResponder(party, goal)
        responder = PersonaResponder(party, self.llm, scripted) if (self.llm.available and party.persona) else scripted
        callers = ([PolyTextCaller(self.settings)] if self.settings.has_poly else []) + [ScriptedCaller()]
        resp = PartyResponse(party_sid=party.sid, status="failed", channel_used="none")
        for caller in callers:
            transcript: list[Turn] = []
            answers: dict[str, Answer] = {}
            try:
                resp.summary = await caller.run(party, goal, responder, emit, transcript, answers)
                resp.status, resp.channel_used = "completed", f"{caller.name} caller / {'claude' if responder is not scripted else 'scripted'} party"
                resp.transcript, resp.answers = transcript, answers
                break
            except Exception as exc:  # noqa: BLE001
                emit("channel_fallback", party=party.sid, party_name=party.name,
                     message=f"{caller.name} caller failed ({exc}); retrying with the next caller")
                scripted.next_q = 0
                if hasattr(responder, "history"):
                    responder.history.clear()
        missing = [q for q in goal.questions if q.id not in resp.answers]
        if missing and resp.transcript:
            resp.answers.update({k: v for k, v in (await extract_answers(self.llm, goal, resp.transcript)).items()
                                 if k not in resp.answers})
        resp.ended_at = now_iso()
        return resp


async def extract_answers(llm: LLM, goal: CallGoal, transcript: list[Turn]) -> dict[str, Answer]:
    """Claude reads the transcript and fills in answers by question id; ordered heuristic otherwise."""
    if llm.available:
        lines = "\n".join(f"{t.speaker.upper()}: {t.text}" for t in transcript)
        qs = "\n".join(f"{q.id}: {q.text}" for q in goal.questions)
        schema = {"type": "object", "properties": {"answers": {"type": "array", "items": {"type": "object", "properties": {
            "question_id": {"type": "string"}, "answer": {"type": "string"},
            "confirms": {"type": ["boolean", "null"]}, "evidence_offered": {"type": "string"}},
            "required": ["question_id", "answer"]}}}, "required": ["answers"]}
        out = await llm.structured("Extract answers from a call transcript. Only use what the other party said.",
                                   f"Questions:\n{qs}\n\nTranscript:\n{lines}", "call_answers", schema)
        if out:
            return {a["question_id"]: Answer(a["question_id"], a["answer"], a.get("confirms"), a.get("evidence_offered", ""))
                    for a in out.get("answers", []) if a.get("question_id")}
    return answers_from_order(goal, transcript)
