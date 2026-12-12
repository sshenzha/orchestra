"""After the calls: the agent's decision, and the follow-up tasks it opens for Norvane's teams.

Rules over what the providers said (from a live call, only a verified person's answers reach us): did the supplier
confirm a process upset (`incident`), and were the seals intact on arrival (`seals`)? Unanswered never counts as
cleared. Only product-quality complaints ask both questions, so other kinds of complaint get no decision here.
"""
from __future__ import annotations

from datetime import date, timedelta

from .graph import SUPERVISOR_ROLE, TEAMS
from .models import PartyResponse

CALLED = ("contact", "contain")


def _said(responses: dict[str, PartyResponse], prefix: str, qid: str) -> tuple[bool | None, str]:
    for sid, r in responses.items():
        if sid.startswith(prefix) and qid in r.answers:
            return r.answers[qid].confirms, r.answers[qid].answer
    return None, ""


def decide_next(nar, responses: dict[str, PartyResponse], claim, employees: dict, company: str) -> dict | None:
    if nar.category != "quality":
        return None
    sup = next((s.name for s in nar.suspects if s.role == "supplier" and s.decision in CALLED), "the supplier")
    car = next((s.name for s in nar.suspects if s.role == "carrier" and s.decision in CALLED), "the haulier")
    upset, upset_said = _said(responses, "supplier:", "incident")
    intact, seals_said = _said(responses, "carrier:", "seals")
    tasks: list[dict] = []

    def task(title: str, role: str, team: str, why: str, days: int) -> None:
        tasks.append({"title": title, "team": team, "owner": (employees.get(role) or {}).get("name", ""),
                      "due": str(date.today() + timedelta(days=days)), "why": why})

    quality = (SUPERVISOR_ROLE, f"{company} quality management")
    logistics = (TEAMS["logistics"]["role"], TEAMS["logistics"]["name"])
    lab = (TEAMS["incoming_qc"]["role"], TEAMS["incoming_qc"]["name"])
    claim_line = f"File the claim of EUR {claim.amount_eur:,.0f} against {claim.counterparty}" if claim else ""

    if upset and intact is not False:
        finding = (f"{sup} is at fault: it confirmed a process upset in May"
                   + (", and the seals were intact, so transport is cleared." if intact else "."))
        action = claim_line or f"Hold {sup} responsible"
        task(f"Get the incident report and certificates of analysis from {sup}", *quality, f"{sup} on the call: {upset_said}", 2)
        task(f"Open a corrective action request (8D) with {sup}", *quality, "Stop the same upset reaching us again.", 5)
        if intact:
            task(f"File {car}'s seal record as evidence; transport is cleared", *logistics, f"{car} on the call: {seals_said}", 2)
        else:
            task(f"Get the seal record from {car} in writing", *logistics, "No verified answer on the seals yet.", 1)
    elif upset and intact is False:
        finding = f"Shared fault: {sup} confirmed an upset and the seals were broken in transit."
        action = "Hold the claim until a retest of retained samples splits the cost"
        task("Retest the retained samples of the suspect lots", *lab, "Split the cost between supplier and haulier.", 3)
        task(f"Get the seal and cleaning records from {car}", *logistics, f"{car} on the call: {seals_said}", 2)
        task(f"Get the incident report from {sup}", *quality, f"{sup} on the call: {upset_said}", 2)
    elif intact is False:
        finding = f"{car} is the likely cause: the seals were broken and {sup} reports no upset."
        action = f"Prepare a transport claim against {car}"
        task(f"Get the seal and cleaning records from {car}", *logistics, f"{car} on the call: {seals_said}", 1)
        task("Retest the retained samples of the suspect lots", *lab, "Confirm the contamination entered in transport.", 3)
    elif upset is False:
        finding = f"Not proven: {sup} reports no upset" + (" and the seals were intact." if intact else ".")
        action = "Do not claim yet"
        task("Retest the retained samples of the suspect lots", *lab, f"{sup} on the call: {upset_said}", 2)
        task(f"Ask {sup} for the outgoing certificates of analysis", *quality, "Compare their results with our incoming test.", 2)
    else:
        finding = "Not proven yet: no verified answer from the providers."
        action = "Do not claim yet"
        task(f"Ask {sup} in writing about a process upset in May", *quality, "The call gave no verified answer.", 1)
        task(f"Ask {car} for the seal record in writing", *logistics, "The call gave no verified answer.", 1)

    for s in nar.suspects:
        if s.decision == "ticket" and s.team in TEAMS:
            team = TEAMS[s.team]
            task(f"Close the control gap: {s.evidence[-1].summary}" if s.evidence else f"Review {team['name']}",
                 team["role"], team["name"], s.reason or "Graph evidence points at our own process.", 5)
    held = [s.name for s in nar.suspects if s.role == "customer" and s.decision == "contain"]
    if held:
        rel = TEAMS["quality_release"]
        task(f"Send the containment notice and credit terms to {' and '.join(held)}", rel["role"], rel["name"],
             "They still hold affected product.", 1)
    return {"finding": finding, "action": action, "tasks": tasks}
