"""Fault shares with confidence and evidence. Deterministic and explainable on purpose:
every share names the evidence ids it rests on and says why in one line."""
from __future__ import annotations

from .models import CallGoal, Evidence, FaultScore, PartyResponse, Suspect

IMPLICATED = 0.5  # a graph prior at or above this means the records already point at the party


def call_evidence(resp: PartyResponse, party_name: str) -> list[Evidence]:
    short = resp.party_sid.split(":")[-1]
    resp.evidence = [Evidence(id=f"C-{short}-{qid}", summary=f"{party_name}: {a.answer}", source=f"call:{resp.party_sid}")
                     for qid, a in resp.answers.items()]
    return resp.evidence


def verdict(resp: PartyResponse | None, goal: CallGoal | None) -> tuple[list[str], list[str], bool]:
    """Answers that point at the party, answers that clear it, and whether it backed its answers with evidence."""
    admits, clears, support = [], [], False
    if not resp or not goal:
        return admits, clears, support
    for q in goal.questions:
        a = resp.answers.get(q.id)
        if not a or a.confirms is None:
            continue
        if q.fault_if is None:
            support = support or bool(a.confirms or a.evidence_offered)
        elif a.confirms == q.fault_if:
            admits.append(a.answer)
        else:
            clears.append(a.answer)
    return admits, clears, support


def _lead(s: Suspect) -> str:
    return s.reason.split(".")[0] if s.reason else "The records point at this party"


def score(suspects: list[Suspect], responses: dict[str, PartyResponse], goals: dict[str, CallGoal]) -> list[FaultScore]:
    scores: list[FaultScore] = []
    for s in suspects:
        if s.decision == "cleared":
            continue
        resp = responses.get(s.sid)
        ev_ids = [e.id for e in s.evidence] + ([e.id for e in resp.evidence] if resp else [])
        if s.decision == "contain":
            share, conf = 0.0, s.confidence
            why = s.evidence[0].summary if s.evidence else "Called for containment only."
        elif s.decision == "ticket":
            share, conf = s.prior, s.confidence
            why = f"{s.evidence[-1].summary} Graph evidence only; nobody has been asked yet."
        else:
            admits, clears, support = verdict(resp, goals.get(s.sid))
            if s.prior >= IMPLICATED:
                if admits:
                    share, conf = min(s.prior + 0.05, 0.9), 0.82 + (0.10 if support else 0.0)
                    why = f"{_lead(s)}; {s.name} confirmed it on the call."
                elif clears:
                    share, conf = s.prior - 0.25, 0.50
                    why = f"{_lead(s)}; {s.name} denied it on the call, so a person must decide."
                else:
                    share, conf = s.prior - 0.10, 0.70
                    why = f"{_lead(s)}; not yet confirmed by {s.name}."
            elif admits:
                share, conf = 0.3, 0.65
                why = f"{s.name} reported a problem on the call: {admits[0]}"
            elif clears:
                share, conf = 0.0, 0.88
                why = f"The records mostly cleared {s.name}, and its answers on the call cleared it too."
            else:
                share, conf = s.prior, 0.65
                why = "The call did not settle it."
        scores.append(FaultScore(party_sid=s.sid, party_name=s.name, share=max(share, 0.0), confidence=round(conf, 2),
                                 evidence_ids=ev_ids, rationale=why))
    total = sum(f.share for f in scores)
    if total > 1:
        for f in scores:
            f.share /= total
        total = 1.0
    scores.append(FaultScore(party_sid="unknown", party_name="Unknown", share=round(1 - total, 2), confidence=1.0,
                             evidence_ids=[], rationale="Share the evidence does not explain."))
    for f in scores:
        f.share = round(f.share, 2)
    return scores


def needs_human(f: FaultScore, threshold: float) -> bool:
    return f.share > 0 and f.party_sid != "unknown" and f.confidence < threshold
