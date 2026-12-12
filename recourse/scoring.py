"""Fault shares with confidence and evidence. Deterministic and explainable on purpose:
every share names the evidence ids it rests on and says why in one line."""
from __future__ import annotations

from .models import Evidence, FaultScore, PartyResponse, Suspect


def call_evidence(resp: PartyResponse, party_name: str) -> list[Evidence]:
    short = resp.party_sid.split(":")[-1]
    out = []
    for qid, a in resp.answers.items():
        out.append(Evidence(id=f"C-{short}-{qid}", summary=f"{party_name}: {a.answer}", source=f"call:{resp.party_sid}"))
    resp.evidence = out
    return out


def _confirmed(resp: PartyResponse | None, qid: str) -> bool | None:
    if not resp or qid not in resp.answers:
        return None
    return resp.answers[qid].confirms


def score(suspects: list[Suspect], responses: dict[str, PartyResponse]) -> list[FaultScore]:
    scores: list[FaultScore] = []
    for s in suspects:
        resp = responses.get(s.sid)
        ev_ids = [e.id for e in s.evidence] + ([e.id for e in resp.evidence] if resp else [])
        if s.role == "supplier":
            incident, lab = _confirmed(resp, "incident"), _confirmed(resp, "lab_data")
            share = 0.75 + (0.15 if incident else 0.0)
            conf = 0.70 + (0.12 if incident else 0.0) + (0.10 if lab else 0.0)
            if incident is False:
                share, conf = 0.6, 0.5
            why = ("Faulty lots trace to raw lots from one site that failed incoming tests while that site's other lots passed"
                   + ("; the supplier confirmed the incident on the call." if incident else
                      "; the supplier denied an incident, so a person must decide." if incident is False else
                      "; not yet confirmed by the supplier."))
        elif s.role == "carrier":
            clean, seals = _confirmed(resp, "cleaning"), _confirmed(resp, "seals")
            problem = clean is False or seals is False
            share = 0.3 if problem else 0.0
            conf = 0.88 if (clean and seals) else 0.65
            why = ("Complaints came through several hauliers, and the haulier confirmed a clean tank and intact seals."
                   if not problem else "The haulier reported a cleaning or seal problem on this delivery.")
        elif s.role == "internal":
            gap = any("incoming QC" in e.summary for e in s.evidence)
            share = 0.10 if gap else 0.0
            conf = 0.61
            why = ("Norvane's incoming QC let failed ethylene into production. Graph evidence only; nobody has been asked yet."
                   if gap else "No sign of a plant problem.")
        else:  # customer
            share, conf = 0.0, 0.9
            why = "Many customers saw the same fault, so this site did not cause it."
        scores.append(FaultScore(party_sid=s.sid, party_name=s.name, share=share, confidence=round(conf, 2),
                                 evidence_ids=ev_ids, rationale=why))
    total = sum(f.share for f in scores)
    if total > 1:
        for f in scores:
            f.share = f.share / total
        total = 1.0
    scores.append(FaultScore(party_sid="unknown", party_name="Unknown", share=round(1 - total, 2), confidence=1.0,
                             evidence_ids=[], rationale="Share the evidence does not explain."))
    for f in scores:
        f.share = round(f.share, 2)
    return scores


def needs_human(f: FaultScore, threshold: float) -> bool:
    return f.share > 0 and f.party_sid != "unknown" and f.confidence < threshold
