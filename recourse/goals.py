"""What to ask each party. Question ids are fixed so answers can be scored; the model may reword the text."""
from __future__ import annotations

from .models import CallGoal, Party, Question


def disclosure(company: str) -> str:
    return (f"Hello, this is an AI agent calling on behalf of {company}. This call is recorded. ")


def build_goal(party: Party, inv: dict, company: str) -> CallGoal:
    cp = inv["complaint"]
    r = inv.get("radius", {})
    window = f"between {r['first_received']} and {r['last_received']}" if r.get("first_received") else ""
    if party.role == "supplier":
        qs = [
            Question("incident", f"Can you confirm an incident at your site in May 2026 that affected ethylene shipped to Teesmouth {window}?",
                     "incident report reference and dates"),
            Question("lab_data", "What were your outgoing acetylene results for those deliveries, and can you send the certificates?",
                     "certificates of analysis"),
            Question("scope", "Which other deliveries from the same period could be affected?", "delivery list"),
            Question("notified", "When did you notify Norvane about the problem?", "date and channel of notice"),
        ]
        purpose = f"Confirm the cause of off-colour product traced to your ethylene, and collect evidence. Complaint {cp['code']}."
        about = "off-colour product that we traced back to ethylene you delivered in May"
    elif party.role == "carrier":
        qs = [
            Question("cleaning", f"For delivery {cp['shipment']}, was the tank cleaned before loading, and what was the previous cargo?",
                     "cleaning certificate"),
            Question("seals", "Were the seals intact on arrival, and did the numbers match the documents?", "seal record"),
            Question("holding", "Are you carrying or holding any Norvane loads from May to July right now?", "list of loads in transit"),
        ]
        purpose = f"Rule out contamination in transport for {cp['shipment']} and find loads still in transit."
        about = f"delivery {cp['shipment']}, which a customer reported as off colour"
    elif party.role == "customer":
        qs = [
            Question("stock", "How much of the affected product do you still hold, and from which deliveries?", "tonnes and delivery numbers"),
            Question("used", "Has any of it gone into production or been sold on?", "tonnes used"),
            Question("quarantine", "Can you quarantine the remaining stock until we confirm the cause?", "yes or no"),
        ]
        purpose = "Containment: find stock on hand and stop further use. Do not discuss fault."
        about = "product we delivered to you between May and July that may be off colour"
    else:
        qs = []
        purpose = "Internal follow-up."
        about = "an internal follow-up"
    opening = disclosure(company) + f"I am calling about {about}."
    return CallGoal(party_sid=party.sid, purpose=purpose, opening=opening, questions=qs)
