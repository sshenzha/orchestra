"""What to ask each party, by role and kind of complaint.

Question ids are fixed so answers can be scored; the model may reword the text. Each
question says which answer points at the party (`fault_if`) and carries a confirming and
a denying scripted answer, so any party the graph turns up can be simulated consistently
with the records.
"""
from __future__ import annotations

from dataclasses import dataclass, replace

from .models import CallGoal, Party, Question, Suspect


@dataclass(frozen=True)
class Script:
    purpose: str
    about: str
    questions: tuple[Question, ...]


Q = Question
TRANSIT_INCIDENT = Q("incident", "Was there any incident in transit, such as a hard stop, a shunt or a load shift?",
                     "driver's report", True, "Yes, the driver reported a load shift after a hard stop on the way.",
                     "No. The trip log shows a normal journey.")
PAPERS = Q("papers", "Can you send the signed delivery papers for that trip?", "signed delivery note", None,
           "Yes, I will send the signed delivery note today.", "I need a written request before I can send them.")

SCRIPTS: dict[tuple[str, str], Script] = {
    ("supplier", "quality"): Script(
        "Confirm the cause of the {problem} traced to your {material}, and collect evidence. Complaint {code}.",
        "a complaint about {problem} that we traced back to {material} you delivered {window}",
        (Q("incident", "Did you have a process upset or quality incident at {site} {window} that could have affected the "
                       "{material} you shipped to {plant}?", "incident report reference and dates", True,
           "Yes. We recorded an incident at {site} in that period: {incident}. I can send the incident report.",
           "No. We have no incident on record at {site} for that period."),
         Q("lab_data", "What were your outgoing {parameter} results for those deliveries, and can you send the certificates?",
           "certificates of analysis", None, "I will send the certificates for every delivery in that window.",
           "I cannot share lab data without a written request."),
         Q("scope", "Which other deliveries from the same period could be affected?", "delivery list", None,
           "I will check and send the list of deliveries from that period.", "I cannot say on the phone."),
         Q("notified", "Did you tell {company} about the problem, and when?", "date and channel of notice", True,
           "Yes, we emailed your purchasing team about it.", "No. We had nothing to report."))),
    ("carrier", "quality"): Script(
        "Rule out contamination in transport for {shipment} and find loads still in transit.",
        "delivery {shipment}, which our customer reported as: {problem}",
        (Q("cleaning", "For delivery {shipment}, was the tank cleaned before loading, and what was the previous cargo?",
           "cleaning certificate", False,
           "Yes, the tank was cleaned and certified before loading. The previous cargo was the same product.",
           "No cleaning certificate was issued for that load, and the previous cargo was a different product."),
         Q("seals", "Were the seals intact on arrival, and did the numbers match the documents?", "seal record", False,
           "Yes, the seals were intact on arrival and the numbers matched the documents.",
           "No. One seal was broken on arrival and its number did not match."),
         Q("holding", "Are you carrying or holding any {company} loads from the same period right now?",
           "list of loads in transit", None, "I will check and send the list of loads still in transit.",
           "No, nothing is in transit."))),
    ("carrier", "damage"): Script(
        "Find out where {shipment} was damaged and collect the delivery papers.",
        "delivery {shipment}, which our customer reported as: {problem}",
        (Q("condition", "When your driver collected {shipment} from {plant}, was the load in good order, and was that "
                        "noted on the consignment note?", "consignment note", True,
           "Yes. The driver signed for a clean load in good order.",
           "No. The driver noted damage at collection and loaded it anyway."),
         TRANSIT_INCIDENT, PAPERS)),
    ("carrier", "seal"): Script(
        "Find out why the seal numbers on {shipment} did not match, and collect the seal log.",
        "delivery {shipment}, where the seal numbers did not match the documents",
        (Q("seal_changed", "Was any seal broken or replaced in transit, for example for a roadside inspection?", "seal log",
           True, "Yes, a seal was replaced during a roadside inspection. The driver forgot to update the papers.",
           "No. The seals were not touched in transit."),
         Q("seal_log", "Can you send the seal log and the driver's notes for that trip?", "seal log", None,
           "Yes, I will send the seal log today.", "I need a written request first."))),
    ("carrier", "quantity"): Script(
        "Find out where the missing quantity on {shipment} went, and collect the weighbridge tickets.",
        "delivery {shipment}, which arrived short",
        (Q("loaded", "Did your driver sign for the full {quantity} tonnes at loading for {shipment}?", "loading ticket", True,
           "Yes, the driver signed for the full quantity at loading.", "No. The driver signed for less than the papers showed."),
         Q("loss", "Was there any loss or leak in transit, or a weight difference at delivery?", "weighbridge tickets", True,
           "Yes, the delivery weight was lower than at loading. We are checking for a leak.",
           "No. The delivery weight matched the loading weight."),
         Q("tickets", "Can you send the weighbridge tickets from loading and delivery?", "weighbridge tickets", None,
           "Yes, I will send both tickets.", "I need a written request first."))),
    ("carrier", "delay"): Script(
        "Find out why {shipment} arrived late, and collect the proof of delivery.",
        "delivery {shipment}, which arrived late",
        (Q("ready", "Was the load ready when your truck arrived to collect it from {plant}?", "collection record", True,
           "Yes, the load was ready and we collected it on schedule.", "No. Our truck waited because the load was not ready."),
         Q("transit", "Was there any hold-up in transit, such as a breakdown or a missed connection?", "trip log", True,
           "Yes, the truck broke down on the way and the load was transferred.", "No. The transit itself went to plan."),
         Q("proof", "Can you send the proof of delivery with the delivery time?", "proof of delivery", None,
           "Yes, I will send the proof of delivery.", "I need a written request first."))),
    ("carrier", "*"): Script(
        "Find out what happened to {shipment} between loading and delivery.",
        "delivery {shipment}, which our customer reported as: {problem}",
        (Q("handover", "Did {shipment} reach the customer complete and as loaded?", "delivery note", False,
           "Yes, it was delivered complete and as loaded.", "No, there was a problem with the load at delivery."),
         TRANSIT_INCIDENT, PAPERS)),
    ("customer", "quality"): Script(
        "Containment: find stock on hand and stop further use. Do not discuss fault.",
        "{product} we delivered to you {window} that may be affected by a quality problem",
        (Q("stock", "How much of the affected product do you still hold, and from which deliveries?",
           "tonnes and delivery numbers", None, "We still hold some of it. I will send the tonnes and delivery numbers today.",
           "No, none is left."),
         Q("used", "Has any of it gone into production or been sold on?", "tonnes used", None,
           "Some of it went into production. I will send the figures.", "No, none has been used."),
         Q("quarantine", "Can you quarantine the remaining stock until we confirm the cause?", "yes or no", None,
           "Yes, we will quarantine it today if you confirm in writing.", "No, we cannot hold it."))),
}


class _Facts(dict):
    def __missing__(self, key: str) -> str:
        return "n/a"


def disclosure(company: str) -> str:
    return f"Hello, this is an AI agent calling on behalf of {company}. This call is recorded. "


def facts(inv: dict, company: str) -> _Facts:
    cp, radius = inv["complaint"], inv.get("radius") or {}
    failed = next((r for r in inv.get("path", []) if r.get("result") == "fail"), {})
    lots = inv.get("lots", [])
    window = (f"between {radius['first_received']} and {radius['last_received']}" if radius.get("first_received")
              else f"around {cp.get('shipped_on')}")
    return _Facts(
        company=company, code=cp["code"], shipment=cp["shipment"], customer=cp["customer"],
        problem=cp["text"][0].lower() + cp["text"][1:], plant=cp.get("plant") or "our plant", window=window,
        quantity=f"{cp.get('quantity') or 0:g}", product=(lots[0].get("grade") if lots else None) or "product",
        material=(failed.get("substance") or "raw material").lower(), site=failed.get("site") or "your site",
        parameter=(failed.get("parameter") or "quality").lower(), incident=failed.get("incident") or "a process upset",
    )


def script_for(role: str, category: str) -> Script | None:
    return SCRIPTS.get((role, category)) or SCRIPTS.get((role, "*"))


def build_goal(who: Party | Suspect, inv: dict, category: str, company: str) -> CallGoal:
    script = script_for(who.role, category)
    if not script:
        return CallGoal(who.sid, "Internal follow-up.", disclosure(company), [])
    f = facts(inv, company)
    questions = [replace(q, text=q.text.format_map(f), yes=q.yes.format_map(f), no=q.no.format_map(f)) for q in script.questions]
    return CallGoal(party_sid=who.sid, purpose=script.purpose.format_map(f),
                    opening=disclosure(company) + f"I am calling about {script.about.format_map(f)}.", questions=questions)


def scripted_answers(goal: CallGoal, implicated: bool) -> dict[str, str]:
    """Answers that agree with the records: a party the graph implicates admits, one it clears denies."""
    out = {}
    for q in goal.questions:
        if q.fault_if is None:
            out[q.id] = q.yes
        else:
            out[q.id] = q.yes if q.fault_if == implicated else q.no
    return out
