"""Who the agent talks to: the graph's suspects, plus what the graph does not hold.

The graph has no phone numbers, contracts or people to talk to. data/parties.yaml adds
contract terms per role (and per party where the demo has them) and hand-written
personas for the rehearsed scenario. Any other party gets a persona built from the
graph facts, so a case works on any complaint without editing the file.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import yaml

from .config import ROOT, Settings
from .goals import scripted_answers
from .models import CallGoal, Party, Suspect

OVERLAY = ROOT / "data" / "parties.yaml"
TITLES = {"supplier": "the quality manager", "carrier": "the operations dispatcher", "customer": "the purchasing lead"}


@lru_cache(maxsize=1)
def load_overlay(path: Path = OVERLAY) -> tuple[dict, dict]:
    data = yaml.safe_load(path.read_text()) or {}
    return data.get("defaults", {}), {p["sid"]: p for p in data.get("parties", [])}


def contract_for(sid: str, role: str) -> dict:
    defaults, overlay = load_overlay()
    return {**defaults.get(role, {}).get("contract", {}), **overlay.get(sid, {}).get("contract", {})}


def build_party(s: Suspect, goal: CallGoal, category: str) -> Party:
    _, overlay = load_overlay()
    o = overlay.get(s.sid, {})
    answers = scripted_answers(goal, implicated=s.prior >= 0.5)
    persona = (f"You are {TITLES.get(s.role, 'the manager')} at {s.name}. You are polite and brief. What you know: "
               + " ".join(answers.values())
               + " If asked anything else, say you will check and call back. Do not admit liability on the call.")
    # Hand-written personas are rehearsed for one kind of complaint; elsewhere they would contradict the records.
    if o.get("category", "quality") == category:
        persona = o.get("persona") or persona
        answers.update({k: v for k, v in (o.get("scripted_answers") or {}).items() if k in answers})
    return Party(sid=s.sid, role=s.role, name=o.get("name", s.name), channel=o.get("channel", "simulated"),
                 persona=persona, scripted_answers=answers, contract=contract_for(s.sid, s.role), reason=s.reason)


def route(parties: list[Party], settings: Settings) -> None:
    """Point parties at real phones or the live laptop call. Keys are a sid or a role; a role key
    takes the first party of that role, so judges can play "the supplier" in any case."""
    used: set[str] = set()

    def pick(keys: dict[str, str] | set[str], p: Party) -> str | None:
        if p.sid in keys:
            return p.sid
        if p.role in keys and p.role not in used:
            used.add(p.role)
            return p.role
        return None

    for p in parties:
        if (key := pick(settings.phones, p)) is not None:
            p.phone, p.channel = settings.phones[key], "polyai_phone"
    used.clear()
    voice = {settings.voice_party} if settings.voice_party else set()
    for p in parties:
        if pick(voice, p) is not None:
            p.channel = "polyai_voice"
            break
    if settings.has_twilio:
        for p in parties:
            if p.sid in settings.twilio_phones:
                p.phone, p.channel = settings.twilio_phones[p.sid], "twilio"
