"""Draft the recovery claim and the customer notices. Plain templates, so they work with no model."""
from __future__ import annotations

from datetime import date, timedelta

from .models import Claim, FaultScore, Party, PartyResponse


def eur(x: float) -> str:
    return f"EUR {x:,.0f}"


def draft_claim(inv: dict, party: Party, fault: FaultScore, resp: PartyResponse | None, company: str) -> Claim:
    failed = {r["raw_lot"]: r for r in inv["path"] if r.get("result") == "fail"}
    radius = inv.get("radius", {})
    unit_price = (inv.get("purchase") or [{}])[0].get("unit_price_eur_t") or 0.0
    po = (inv.get("purchase") or [{}])[0].get("po", "n/a")
    tonnes = radius.get("raw_tonnes") or sum(r["tonnes"] for r in failed.values())
    sibs = [s for s in inv.get("siblings", []) if s.get("text") == inv["complaint"]["text"]]
    remedies = sum(s.get("invoice_eur") or 0 for s in sibs)

    breakdown = [
        {"item": f"Non-conforming ethylene, {radius.get('raw_lots', len(failed))} lots under {po}",
         "basis": f"{tonnes:,.0f} t at {eur(unit_price)}/t", "amount_eur": round(tonnes * unit_price, 2)},
        {"item": f"Customer remedies for {len(sibs)} colour complaints", "basis": "credit of the invoiced value",
         "amount_eur": round(remedies, 2)},
    ]
    loss = sum(b["amount_eur"] for b in breakdown)
    share_amount = loss * fault.share
    cap = party.contract.get("liability_cap_eur")
    amount = min(share_amount, cap) if cap else share_amount
    window = int(party.contract.get("claim_window_days", 60))
    deadline = str(date.today() + timedelta(days=window))
    basis = party.contract.get("basis", "Supply contract, conformity to specification")
    ref = ""
    if resp and "incident" in resp.answers:
        ref = f" On the call, {party.name} said: \"{resp.answers['incident'].answer}\""

    text = (
        f"To: {party.name}, commercial and quality teams\n"
        f"From: {company}, Quality\n"
        f"Subject: Notice of claim, off-specification ethylene delivered to Teesmouth, May 2026\n\n"
        f"Between {radius.get('first_received', 'n/a')} and {radius.get('last_received', 'n/a')} you delivered "
        f"{radius.get('raw_lots', len(failed))} lots of ethylene ({tonnes:,.0f} t) under {po} that failed our incoming test "
        f"for acetylene. The ethylene went into {radius.get('eo_lots', 'n/a')} ethylene oxide lots and "
        f"{radius.get('finished_lots', 'n/a')} finished lots, shipped to {radius.get('customers', 'n/a')} customers in "
        f"{radius.get('countries', 'n/a')} countries.{ref}\n\n"
        f"We attribute {fault.share:.0%} of the loss to you (confidence {fault.confidence:.2f}). "
        f"We claim {eur(amount)}"
        + (f", the liability cap under the contract; the remaining {eur(share_amount - amount)} is referred to our insurer"
           if cap and share_amount > cap else "")
        + f".\nBasis: {basis}.\nPlease reply by {deadline}. The evidence list is attached.\n"
    )
    return Claim(counterparty_sid=party.sid, counterparty=party.name, amount_eur=round(amount, 2), basis=basis,
                 deadline=deadline, evidence_ids=fault.evidence_ids, breakdown=breakdown, cap_eur=cap,
                 uncovered_eur=round(max(share_amount - amount, 0), 2), text=text)


def draft_notices(inv: dict, responses: dict[str, PartyResponse], parties: list[Party], company: str) -> list[dict]:
    notices = []
    for p in parties:
        if p.role != "customer":
            continue
        r = responses.get(p.sid)
        held = r.answers["stock"].answer if r and "stock" in r.answers else "unknown"
        notices.append({
            "to": p.name, "sid": p.sid,
            "text": (f"Dear {p.name},\nProduct we delivered to you between May and July 2026 may be off colour because of a "
                     f"raw material problem at one of our suppliers. Please keep the remaining stock in quarantine. "
                     f"You told us: {held}\nWe will confirm a credit or replacement within 5 working days.\n{company}, Quality"),
        })
    return notices
