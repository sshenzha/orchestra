"""Draft the recovery claim and the customer notices. Plain templates, so they work with no model."""
from __future__ import annotations

from datetime import date, timedelta

from .models import Claim, FaultScore, Party, PartyResponse
from .narrowing import Narrowing, eur

REMEDY = {  # what we tell the customer who complained, by kind of complaint
    "quality": "We will confirm a credit or replacement within 5 working days.",
    "delay": "We will credit the penalty due under your contract.",
    "damage": "We will replace the damaged goods or credit them within 5 working days.",
    "seal": "We will send corrected documents today.",
    "quantity": "We will credit or deliver the missing quantity within 5 working days.",
    "coa": "We are sending the certificate of analysis today.",
    "sds": "We are sending the safety data sheet in the right language today.",
    "billing": "We will issue a credit note for any overcharge within 5 working days.",
}


def _same_fault(inv: dict) -> list[dict]:
    cp = inv["complaint"]
    sibs = [s for s in inv.get("siblings", []) if s.get("text") == cp["text"]]
    return sibs or [{"code": cp["code"], "invoice_eur": cp.get("invoice_eur")}]


def draft_claim(inv: dict, nar: Narrowing, party: Party, fault: FaultScore, resp: PartyResponse | None,
                company: str) -> Claim:
    cp, radius = inv["complaint"], inv.get("radius") or {}
    failed = next((r for r in inv.get("path", []) if r.get("result") == "fail"), {})
    sibs = _same_fault(inv)
    remedies = round(sum(s.get("invoice_eur") or 0 for s in sibs), 2)
    if party.role == "supplier" and radius.get("anchor") == "raw":
        material = (failed.get("substance") or "raw material").lower()
        tonnes, price = radius.get("raw_tonnes") or 0.0, radius.get("unit_price_eur_t") or 0.0
        po = ", ".join(radius.get("purchase_orders") or []) or "n/a"
        mid = (radius.get("mid_substances") or ["intermediate"])[0].lower()
        breakdown = [
            {"item": f"Non-conforming {material}, {radius.get('raw_lots')} lots under {po}",
             "basis": f"{tonnes:,.0f} t at {eur(price)}/t", "amount_eur": round(tonnes * price, 2)},
            {"item": f"Customer remedies for {len(sibs)} complaints about the same fault", "basis": "credit of the invoiced value",
             "amount_eur": remedies},
        ]
        subject = f"Notice of claim, non-conforming {material} delivered to {cp.get('plant') or company}"
        facts = (f"Between {radius.get('first_received')} and {radius.get('last_received')} you delivered "
                 f"{radius.get('raw_lots')} lots of {material} ({tonnes:,.0f} t) under {po} that failed our incoming test for "
                 f"{(failed.get('parameter') or 'quality').lower()}. The {material} went into {radius.get('mid_lots')} {mid} "
                 f"lots and {radius.get('finished_lots')} finished lots, shipped to {radius.get('customers')} customers in "
                 f"{radius.get('countries')} countries.")
    else:
        breakdown = [{"item": f"Goods on delivery {cp['shipment']}", "basis": f"{cp.get('quantity') or 0:g} t, invoiced value",
                      "amount_eur": round(cp.get("invoice_eur") or 0.0, 2)}]
        if nar.category == "delay" and cp.get("order_penalty_eur"):
            breakdown.append({"item": "Contract penalty owed to the customer", "basis": f"order {cp.get('order_code')}",
                              "amount_eur": round(cp["order_penalty_eur"], 2)})
        subject = f"Notice of claim, {nar.label.lower()} on delivery {cp['shipment']}"
        facts = (f"On {cp.get('shipped_on')} you carried delivery {cp['shipment']} ({cp.get('quantity') or 0:g} t) to "
                 f"{cp['customer']}. On {cp.get('received_on')} the customer reported: \"{cp['text']}\".")
    loss = sum(b["amount_eur"] for b in breakdown)
    share_amount = loss * fault.share
    cap = party.contract.get("liability_cap_eur")
    amount = min(share_amount, cap) if cap else share_amount
    deadline = str(date.today() + timedelta(days=int(party.contract.get("claim_window_days", 60))))
    basis = party.contract.get("basis", "Contract terms, conformity to specification")
    said = next((a.answer for a in (resp.answers.values() if resp else []) if a.confirms), "")
    text = (
        f"To: {party.name}, commercial and quality teams\nFrom: {company}, Quality\nSubject: {subject}\n\n"
        f"{facts}" + (f" On the call, {party.name} said: \"{said}\"" if said else "") + "\n\n"
        f"We attribute {fault.share:.0%} of the loss to you (confidence {fault.confidence:.2f}). We claim {eur(amount)}"
        + (f", the liability cap under the contract; the remaining {eur(share_amount - amount)} is referred to our insurer"
           if cap and share_amount > cap else "")
        + f".\nBasis: {basis}.\nPlease reply by {deadline}. The evidence list is attached.\n"
    )
    return Claim(counterparty_sid=party.sid, counterparty=party.name, amount_eur=round(amount, 2), basis=basis,
                 deadline=deadline, evidence_ids=fault.evidence_ids, breakdown=breakdown, cap_eur=cap,
                 uncovered_eur=round(max(share_amount - amount, 0), 2), text=text)


def draft_notices(inv: dict, nar: Narrowing, responses: dict[str, PartyResponse], parties: list[Party],
                  lead: FaultScore | None, company: str) -> list[dict]:
    cp, radius = inv["complaint"], inv.get("radius") or {}
    window = (f"between {radius['first_received']} and {radius['last_received']}" if radius.get("first_received") else "recently")
    cause = f"Our records trace it to {lead.party_name}." if lead else "We are still tracing the cause."
    notices = [{"to": cp["customer"], "sid": cp["customer_sid"],
                "text": (f"Dear {cp['customer']},\nThank you for complaint {cp['code']} about delivery {cp['shipment']}: "
                         f"\"{cp['text']}\". {cause} {REMEDY.get(nar.category, 'We will reply within 5 working days.')}\n"
                         f"{company}, Quality")}]
    for p in parties:
        if p.role != "customer" or p.sid == cp["customer_sid"]:
            continue
        r = responses.get(p.sid)
        held = r.answers["stock"].answer if r and "stock" in r.answers else "unknown"
        notices.append({"to": p.name, "sid": p.sid,
                        "text": (f"Dear {p.name},\nProduct made from material received {window} may be affected by a quality "
                                 f"problem. Please keep the remaining stock in quarantine. You told us: {held}\n"
                                 f"We will confirm a credit or replacement within 5 working days.\n{company}, Quality")})
    return notices
