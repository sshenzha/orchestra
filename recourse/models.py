"""Core objects of a case. Plain dataclasses so they serialise straight to the dashboard."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any


def now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


@dataclass
class Evidence:
    id: str
    summary: str
    source: str  # "graph" or "call:<party sid>"
    ref: str | None = None  # graph sid the evidence points at, if any


@dataclass
class Suspect:
    """A party that could be at fault, how likely that is from the graph alone, and what to do about it."""
    sid: str
    role: str  # supplier, carrier, internal, customer
    name: str
    prior: float  # 0..1 likelihood of fault from graph evidence alone
    evidence: list[Evidence] = field(default_factory=list)
    decision: str = "contact"  # contact | contain | ticket | cleared
    reason: str = ""
    confidence: float = 0.9  # how sure the graph alone is, for parties nobody calls
    team: str | None = None  # key into graph.TEAMS for internal work items


@dataclass
class Party:
    sid: str
    role: str
    name: str
    channel: str = "simulated"  # simulated | polyai_voice | polyai_phone | twilio
    phone: str | None = None
    persona: str = ""
    scripted_answers: dict[str, str] = field(default_factory=dict)
    contract: dict[str, Any] = field(default_factory=dict)
    reason: str = ""  # why the agent contacts this party


@dataclass
class Question:
    id: str
    text: str
    evidence_wanted: str = ""
    fault_if: bool | None = None  # the `confirms` value that points at the party; None for information only
    yes: str = ""  # scripted answer that confirms
    no: str = ""  # scripted answer that denies


@dataclass
class CallGoal:
    party_sid: str
    purpose: str
    opening: str
    questions: list[Question]


@dataclass
class Turn:
    speaker: str  # agent | party
    text: str
    at: str = field(default_factory=now_iso)


@dataclass
class Answer:
    question_id: str
    answer: str
    confirms: bool | None = None  # did the party say yes to the question?
    evidence_offered: str = ""


@dataclass
class PartyResponse:
    party_sid: str
    status: str  # completed | no_answer | failed
    channel_used: str
    answers: dict[str, Answer] = field(default_factory=dict)
    transcript: list[Turn] = field(default_factory=list)
    summary: str = ""
    evidence: list[Evidence] = field(default_factory=list)
    started_at: str = field(default_factory=now_iso)
    ended_at: str | None = None


@dataclass
class FaultScore:
    party_sid: str
    party_name: str
    share: float  # 0..1, all shares sum to 1 including "unknown"
    confidence: float  # 0..1
    evidence_ids: list[str]
    rationale: str


@dataclass
class Claim:
    counterparty_sid: str
    counterparty: str
    amount_eur: float
    basis: str
    deadline: str
    evidence_ids: list[str]
    breakdown: list[dict[str, Any]]
    cap_eur: float | None
    uncovered_eur: float
    text: str
    status: str = "draft"  # draft | approved | on hold


def to_dict(obj: Any) -> Any:
    if hasattr(obj, "__dataclass_fields__"):
        return asdict(obj)
    if isinstance(obj, list):
        return [to_dict(o) for o in obj]
    if isinstance(obj, dict):
        return {k: to_dict(v) for k, v in obj.items()}
    return obj
