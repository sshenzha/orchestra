"""The one interface every way of reaching a party implements, plus shared helpers."""
from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any, Protocol

from ..models import Answer, CallGoal, Party, PartyResponse, Turn

Emit = Callable[..., Any]  # emit(kind, **data), from CaseEvents


class PartyChannel(Protocol):
    name: str

    async def contact(self, party: Party, goal: CallGoal, emit: Emit) -> PartyResponse: ...


CALLER_TOOLS = [
    {
        "type": "function",
        "name": "record_answer",
        "description": "Record the other person's answer to one of the questions. Call it right after they answer.",
        "parameters": {
            "type": "object",
            "properties": {
                "question_id": {"type": "string", "description": "id of the question that was answered"},
                "answer": {"type": "string", "description": "their answer in one or two plain sentences"},
                "confirms": {"type": "boolean", "description": "true if the answer confirms what was asked, false if it denies it"},
                "evidence_offered": {"type": "string", "description": "documents or references they offered, if any"},
            },
            "required": ["question_id", "answer"],
        },
    },
    {
        "type": "function",
        "name": "end_call",
        "description": "Call once every question is answered and you have said goodbye.",
        "parameters": {
            "type": "object",
            "properties": {"summary": {"type": "string", "description": "one-sentence summary of what was learned"}},
            "required": ["summary"],
        },
    },
]


def caller_instructions(goal: CallGoal, party: Party, company: str) -> str:
    qs = "\n".join(f"- {q.id}: {q.text} (evidence wanted: {q.evidence_wanted})" for q in goal.questions)
    return (
        f"You are an AI agent making a phone call on behalf of {company} to {party.name}.\n"
        f"Your first words must be: \"{goal.opening}\"\n"
        f"Purpose: {goal.purpose}\n"
        f"Ask these questions one at a time and wait for each answer:\n{qs}\n"
        "After each answer, call record_answer with the question id. Keep every turn short and polite. "
        "Do not say who is at fault and do not make promises about money. If they ask for a human, say a named "
        f"person from {company} will call back today. When all questions are answered, thank them, say goodbye, "
        "then call end_call."
    )


_NEG = re.compile(r"\b(no|not|never|deny|denies|don't|didn't|cannot|can't|none)\b", re.I)
_POS = re.compile(r"\b(yes|confirm|confirmed|correct|we did|we had|that's right|intact|cleaned|will|send|sent|ppm|report)\b", re.I)


def guess_confirms(text: str) -> bool | None:
    pos, neg = bool(_POS.search(text)), bool(_NEG.search(text))
    if pos and not neg:
        return True
    if neg and not pos:
        return False
    return None


def answers_from_order(goal: CallGoal, transcript: list[Turn]) -> dict[str, Answer]:
    """Fallback extraction: the n-th party reply after a question answers that question."""
    answers: dict[str, Answer] = {}
    qi = 0
    asked = False
    for t in transcript:
        if t.speaker == "agent" and "?" in t.text:
            asked = True
        elif t.speaker == "party" and asked and qi < len(goal.questions):
            q = goal.questions[qi]
            answers[q.id] = Answer(q.id, t.text, guess_confirms(t.text))
            qi += 1
            asked = False
    return answers
