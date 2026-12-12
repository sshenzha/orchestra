"""Phone calls in flight. PolyAI's hosted agent runs the real call; it fetches its brief from us
and posts each answer back over HTTP (see app.py, /api/polyai/*), which lands here."""
from __future__ import annotations

import asyncio
import re
import secrets
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from .models import Answer, CallGoal, Party, Turn, now_iso

Emit = Callable[..., Any]


def digits(number: str) -> str:
    return re.sub(r"\D", "", number or "")


def mask(number: str) -> str:
    """The dashboard is projected; never show a judge's full number."""
    d = digits(number)
    return f"+{d[:2]} ••• ••{d[-3:]}" if len(d) > 5 else "a hidden number"


@dataclass
class PhoneCall:
    id: str
    case_id: str
    party: Party
    goal: CallGoal
    emit: Emit
    number: str
    answers: dict[str, Answer] = field(default_factory=dict)
    transcript: list[Turn] = field(default_factory=list)
    summary: str = ""
    connected: bool = False
    open: bool = True
    ended: asyncio.Event = field(default_factory=asyncio.Event)
    opened_at: str = field(default_factory=now_iso)

    def _ev(self, kind: str, **data: Any) -> None:
        self.emit(kind, party=self.party.sid, party_name=self.party.name, **data)

    def remaining(self) -> list[str]:
        return [q.id for q in self.goal.questions if q.id not in self.answers]

    def brief(self) -> dict:
        if not self.connected:
            self.connected = True
            self._ev("call_connected", message=f"{self.party.name} picked up")
        return {
            "call_id": self.id,
            "case_id": self.case_id,
            "party_name": self.party.name,
            "opening": self.goal.opening,
            # The hosted agent's greeting already gives the AI-agent and recording disclosure.
            "reason": self.goal.opening.split("recorded. ", 1)[-1],
            "purpose": self.goal.purpose,
            "questions": [{"id": q.id, "text": q.text, "evidence_wanted": q.evidence_wanted} for q in self.goal.questions],
            "remaining": self.remaining(),
        }

    def record(self, question_id: str, answer: str, confirms: bool | None, evidence_offered: str = "") -> None:
        q = next((q for q in self.goal.questions if q.id == question_id), None)
        self.answers[question_id] = Answer(question_id, answer, confirms, evidence_offered)
        asked = q.text if q else question_id
        self.transcript += [Turn("agent", asked), Turn("party", answer)]
        # The hosted agent only reports answers, so the dashboard shows each question with its answer as the transcript.
        self._ev("turn", speaker="agent", text=asked)
        self._ev("turn", speaker="party", text=answer)
        self._ev("answer", question_id=question_id, answer=answer)

    def finish(self, summary: str = "") -> None:
        self.summary = summary or self.summary
        self.ended.set()


class CallRegistry:
    def __init__(self) -> None:
        self._calls: dict[str, PhoneCall] = {}

    def open(self, case_id: str, party: Party, goal: CallGoal, emit: Emit, number: str) -> PhoneCall:
        call = PhoneCall(id=secrets.token_hex(4), case_id=case_id, party=party, goal=goal, emit=emit, number=number)
        self._calls[call.id] = call
        return call

    def close(self, call: PhoneCall) -> None:
        call.open = False

    def find(self, call_id: str = "", number: str = "") -> PhoneCall | None:
        """By call id, else the newest open call to that number (the hosted agent always knows conv.caller_number)."""
        if call_id and call_id in self._calls:
            return self._calls[call_id]
        tail = digits(number)[-9:]
        if not tail:
            return None
        matches = [c for c in self._calls.values() if c.open and digits(c.number).endswith(tail)]
        return matches[-1] if matches else None

    def open_calls(self) -> list[PhoneCall]:
        return [c for c in self._calls.values() if c.open]
