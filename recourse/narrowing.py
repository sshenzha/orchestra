"""Graph-first narrowing: what kind of failure is this, and who could have caused it?

The method is the same for every complaint: compare the failed goods with good ones and
keep what only the failed ones share. Each check looks at one kind of party (supplier,
Norvane's own teams, the haulier, the customers) and either keeps it as a suspect or
clears it, always with the evidence. Only parties marked `contact` or `contain` get a
call; Norvane's own teams get a work item, never a call.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from datetime import date

from .graph import TEAMS
from .models import Evidence, Suspect

# First match wins, so narrower words come first: "Seal number did not match documents" is a seal problem.
CATEGORIES: list[tuple[str, str, str]] = [
    ("seal", "Seal mismatch", r"\bseals?\b"),
    ("delay", "Late delivery", r"\blate\b|\bdelay|on[- ]time"),
    ("damage", "Damaged in transit", r"damage|\bleak|\bdent|broken|puncture"),
    ("quantity", "Short delivery", r"\bshort\b|underweight|quantity"),
    ("coa", "Missing certificate of analysis", r"\bcoa\b|certificate of analysis"),
    ("sds", "Wrong safety data sheet", r"\bsds\b|safety data sheet"),
    ("billing", "Invoice dispute", r"invoice|\bprice|overcharg|billing"),
    ("quality", "Product quality",
     r"colou?r|yellow|hazy|haze|cloudy|water|purity|contamin|off[- ]spec|specification|odou?r|smell|particle"),
]
BULK_MODES = ("tank", "barge")  # tank car, road tanker, ISO tank, coastal tanker, barge
# Languages a safety data sheet must be in for the delivery country, where the graph holds one.
SDS_LANGUAGES = {"DE": {"de"}, "AT": {"de"}, "CH": {"de"}, "NL": {"nl"}, "BE": {"nl"}, "GB": {"en"}, "IE": {"en"}}
# Prior that the haulier caused a transport-type complaint before looking at its record.
CARRIER_BASE = {"damage": 0.5, "delay": 0.5, "seal": 0.4, "quantity": 0.35, "coa": 0.1, "other": 0.2}
CALL = ("contact", "contain")


def classify(text: str, inv: dict | None = None) -> tuple[str, str]:
    low = (text or "").lower()
    for key, label, pattern in CATEGORIES:
        if re.search(pattern, low):
            return key, label
    if inv and (inv.get("release_fails") or any(r.get("result") == "fail" for r in inv.get("path", []))):
        return "quality", "Product quality"
    return "other", "Other complaint"


def num(x, unit: str = "") -> str:
    if not isinstance(x, (int, float)):
        return "n/a"
    s = f"{x:.1f}" if abs(x) >= 0.5 else f"{x:.3g}"
    return f"{s} {unit}".strip()


def eur(x: float | None) -> str:
    return f"EUR {x or 0:,.0f}"


def eur_short(x: float | None) -> str:
    x = x or 0
    return f"€{x / 1e6:.2f}m" if x >= 1e6 else f"€{x / 1e3:.0f}k" if x >= 1e4 else f"€{x:,.0f}"


def days_between(earlier: str | None, later: str | None) -> int | None:
    if not earlier or not later:
        return None
    return (date.fromisoformat(later[:10]) - date.fromisoformat(earlier[:10])).days


@dataclass
class Narrowing:
    category: str
    label: str
    suspects: list[Suspect]
    hops: list[dict]
    radius: dict
    not_called: str

    @property
    def to_call(self) -> list[Suspect]:
        return [s for s in self.suspects if s.decision in CALL]


def narrow(inv: dict, max_customers: int = 2) -> Narrowing:
    return _Narrower(inv, max_customers).run()


class _Narrower:
    def __init__(self, inv: dict, max_customers: int):
        self.inv, self.cp = inv, inv["complaint"]
        self.max_customers = max_customers
        self.category, self.label = classify(self.cp["text"], inv)
        self.failed_raw = [r for r in inv.get("path", []) if r.get("result") == "fail"]
        self.radius = inv.get("radius") or {}
        self.late_days = days_between(self.cp.get("requested_on"), self.cp.get("shipped_on"))
        self.suspects: list[Suspect] = []
        self._n = 0
        self._shipped_short = False

    def run(self) -> Narrowing:
        checks = {
            "quality": [self.supplier, self.internal_quality, self.carrier_quality, self.customers],
            "delay": [self.internal_delay, self.carrier_transport],
            "damage": [self.carrier_transport],
            "seal": [self.carrier_transport, self.internal_seal],
            "quantity": [self.internal_quantity, self.carrier_transport],
            "coa": [self.internal_coa, self.carrier_transport],
            "sds": [self.internal_sds],
            "billing": [self.internal_billing],
            "other": [self.internal_quality, self.carrier_transport],
        }[self.category]
        for check in checks:
            check()
        return Narrowing(self.category, self.label, self.suspects, self.hops(), self.radius_view(), self.not_called())

    # ---------- helpers ----------

    def ev(self, summary: str, ref: str | None = None) -> Evidence:
        self._n += 1
        return Evidence(id=f"G{self._n}", summary=summary, source="graph", ref=ref)

    def add(self, **kw) -> None:
        self.suspects.append(Suspect(**kw))

    def internal(self, team: str, prior: float, evidence: list[Evidence], reason: str, signals: int = 1) -> None:
        self.add(sid=f"internal:norvane_{team}", role="internal", name=TEAMS[team]["name"], prior=round(min(prior, 0.9), 2),
                 evidence=evidence, decision="ticket" if prior > 0 else "cleared", reason=reason,
                 confidence=round(min(0.51 + 0.10 * signals, 0.85), 2), team=team)

    def nc_evidence(self, site_sid: str | None) -> list[Evidence]:
        """Our own non-conformance records, attached only to the party they name (a supplier site, or none for our plant)."""
        return [self.ev(f"Our non-conformance {nc['code']} gives the root cause as: {nc['root_cause']}.", site_sid)
                for nc in self.inv.get("nonconformances", []) if nc.get("root_cause") and nc.get("site_sid") == site_sid]

    def same_fault_siblings(self) -> list[dict]:
        sibs = [s for s in self.inv.get("siblings", []) if s.get("text") == self.cp["text"]]
        return sibs or [{"code": self.cp["code"], "carrier": self.cp["carrier"], "customer": self.cp["customer"],
                         "invoice_eur": self.cp.get("invoice_eur")}]

    def carrier_record(self) -> tuple[Evidence | None, float | None]:
        """Does this haulier carry more complaints of this kind than its share of all deliveries?"""
        cp = self.cp
        fault = {r["sid"]: r["complaints"] for r in self.inv.get("same_fault_carriers", [])}
        volume = {r["sid"]: r["shipments"] for r in self.inv.get("carrier_volumes", [])}
        n, total = sum(fault.values()), sum(volume.values())
        share = volume.get(cp["carrier_sid"], 0) / total if total else 0
        if n < 3 or not share:
            return self.ev("Too few complaints of this kind in the graph to compare hauliers.", None), None
        mine = fault.get(cp["carrier_sid"], 0)
        lift = (mine / n) / share
        verdict = (": more than its share." if lift >= 1.5 else
                   ": less than its share." if lift <= 0.7 else ": about its share, so no worse than the other hauliers.")
        return self.ev(f"{cp['carrier']} carried {mine} of the {n} complaints of this kind but {share:.0%} of all "
                       f"deliveries{verdict}", cp["carrier_sid"]), lift

    # ---------- suppliers ----------

    def supplier(self) -> None:
        sup = self.inv.get("supplier") or {}
        by_supplier: dict[str, list[dict]] = {}
        for r in self.inv.get("path", []):
            by_supplier.setdefault(r["supplier_sid"], []).append(r)
        for sid, rows in by_supplier.items():
            bad = [r for r in rows if r.get("result") == "fail"]
            top = (bad or rows)[0]
            material = (top.get("substance") or "raw material").lower()
            if not bad:
                tested = {r["raw_lot"] for r in rows if r.get("result")}
                msg = (f"All {len(tested)} {material} lots from {top['supplier']} behind this delivery passed incoming tests."
                       if tested else f"No failed test is on record for the {material} from {top['supplier']} behind this delivery.")
                self.add(sid=sid, role="supplier", name=top["supplier"], prior=0.0, evidence=[self.ev(msg, top["site_sid"])],
                         decision="cleared", reason="Its material passed every incoming test.")
                continue
            unit, param = top.get("unit") or "", (top.get("parameter") or "quality").lower()
            vals = sorted(r["value"] for r in bad if r.get("value") is not None)
            evidence = [self.ev(f"{len({r['raw_lot'] for r in bad})} raw {material} lots behind this complaint failed incoming "
                                f"testing for {param} ({num(vals[0], unit)} to {num(vals[-1], unit)}).", top["raw_sid"])]
            prior = 0.6
            base = {b["result"]: b for b in sup.get("site_baseline", [])}
            if base.get("pass") and base.get("fail"):
                evidence.append(self.ev(f"Same site, same weeks: {base['pass']['lots']} lots passed at "
                                        f"{num(base['pass']['avg_value'], unit)} on average; {base['fail']['lots']} failed at "
                                        f"{num(base['fail']['avg_value'], unit)}.", top["site_sid"]))
                prior += 0.15
            others = sup.get("other_sites", [])
            if others and all(o["fails"] == 0 for o in others):
                evidence.append(self.ev(f"{material.capitalize()} from the other sites in the same weeks passed every test ("
                                        + ", ".join(f"{o['site']} {o['lots']} lots" for o in others) + ").", None))
                prior += 0.05
            if top.get("incident"):
                evidence.append(self.ev(f"The graph records an incident at {top['site']}: {top['incident']}.", top["site_sid"]))
                prior += 0.05
            self.add(sid=sid, role="supplier", name=top["supplier"], prior=round(min(prior, 0.9), 2),
                     evidence=evidence + self.nc_evidence(top["site_sid"]), decision="contact",
                     reason="Failed lots share one source that good lots do not. Ask for the incident record and lab data.")

    # ---------- Norvane's own teams ----------

    def internal_quality(self) -> None:
        inv = self.inv
        alarms, fails = inv.get("lot_alarms", []), inv.get("release_fails", [])
        key_devs = [d for d in inv.get("deviations", []) if d.get("alarm_sid") or d.get("severity") == "major"]
        if self.failed_raw:
            # The cause is upstream; Norvane's share is letting failed material into production.
            gap = (inv.get("supplier") or {}).get("qc_gap", [])
            evidence = [self.ev("No plant alarm is linked to the finished lots in this complaint." if not alarms else
                                f"{len(alarms)} plant alarms are linked to these lots.", None)]
            if gap:
                evidence.append(self.ev(f"{len(gap)} raw lots failed incoming testing but were still used in production. "
                                        "The incoming QC control did not stop them.", "control:incoming_qc"))
            self.internal("incoming_qc", 0.10 if gap else 0.0, evidence, "Internal team: open a work item, do not phone.")
            return
        evidence, prior, signals = [], 0.0, 0
        if alarms:
            a = alarms[0]
            evidence.append(self.ev(f"Plant alarm {a['code']} on {a.get('tag') or 'the line'} hit these lots: {a['name']}"
                                    + (f". Cause: {a['cause']}." if a.get("cause") else "."), a["sid"]))
            prior, signals = prior + 0.4, signals + 1
        if key_devs:
            d = key_devs[0]
            evidence.append(self.ev(f"Deviation {d['code']} on lot {d['lot']}: {d['name']}.", None))
            prior, signals = prior + 0.2, signals + 1
        if fails:
            f = fails[0]
            limit = (f"a limit of {f['limit_high']:g}" if f.get("limit_high") is not None else
                     f"a minimum of {f['limit_low']:g}" if f.get("limit_low") is not None else "its specification")
            evidence.append(self.ev(f"Lot {f['lot']} failed its release test for {f['parameter'].lower()} "
                                    f"({num(f['value'], f['unit'])} against {limit}) before it shipped.", f["lot_sid"]))
            prior, signals = prior + 0.1, signals + 1
        if prior:
            self.internal("plant_ops", min(prior, 0.8), evidence + self.nc_evidence(None),
                          "The lots went wrong in our own plant. Open a work item for the process engineers.", signals)
        released = sorted({f["lot"] for f in fails} & {lot["code"] for lot in inv.get("lots", []) if lot.get("concession")})
        if released:
            self.internal("quality_release", 0.2, [self.ev(f"Lot {', '.join(released)} failed release and was still shipped "
                                                           "under concession.", None)],
                          "A lot that failed release was shipped under concession. Check who signed it.", 2)
        if not prior and not released:
            self.internal("plant_ops", 0.0, [self.ev("Every lot on this delivery passed its release tests, and no plant alarm "
                                                     "or deviation is linked to them.", None)], "Our plant records are clean.")

    def internal_delay(self) -> None:
        cp, events = self.cp, self.inv.get("delay_events", [])
        left_late = self.late_days is not None and self.late_days > 0
        if events:
            e = events[0]
            evidence = [self.ev(f"Order {cp.get('order_code')} was held up by plant alarm {e['code']}: {e['name']} "
                                f"({(e.get('started_at') or '')[:10]} to {(e.get('ended_at') or '')[:10]}).", e["sid"])]
            team, prior, signals = "plant_ops", 0.6, 1
            if e.get("work_order") and e.get("deferred"):
                evidence.append(self.ev(f"The trip came from work order {e['work_order']} on {e['tag']}, planned for "
                                        f"{e['planned_on']} and deferred ({e['deferral_reason']}). {e['deferrals']} work orders on "
                                        f"{e['tag']} were deferred in all.", None))
                team, prior, signals = "maintenance", 0.85, signals + 1
            if e.get("orders"):
                evidence.append(self.ev(f"The same event delayed {e['orders']} orders for {e['customers']} customers, with "
                                        f"{eur(e.get('penalty_eur'))} in contract penalties.", e["sid"]))
                signals += 1
            if left_late:
                evidence.append(self.ev(f"The delivery left the plant {self.late_days} days after the requested date "
                                        f"({cp['requested_on']}).", cp["shipment_sid"]))
            self.internal(team, prior, evidence, "The delay started in our own plant. Open a work item, do not phone.", signals)
        elif left_late:
            self.internal("logistics", 0.6, [self.ev(f"The delivery left the plant {self.late_days} days after the requested "
                                                     f"date ({cp['requested_on']}), and no plant event is recorded against the "
                                                     "order.", cp["shipment_sid"])], "We shipped late. Open a work item for dispatch.")
        else:
            self.internal("logistics", 0.0, [self.ev(f"The delivery left on {cp.get('shipped_on')}, on or before the requested "
                                                     f"date {cp.get('requested_on')}.", cp["shipment_sid"])], "We shipped on time.")

    def internal_seal(self) -> None:
        self.internal("logistics", 0.15, [self.ev("The graph holds no seal numbers, so our own dispatch papers cannot be "
                                                  "checked from the records.", None)],
                      "Check the seal numbers on our dispatch papers.")

    def internal_quantity(self) -> None:
        cp = self.cp
        shipped, ordered = cp.get("quantity"), cp.get("ordered_qty")
        if shipped and ordered and shipped < ordered - 0.01:
            self._shipped_short = True
            self.internal("logistics", 0.7, [self.ev(f"Our dispatch record shows {shipped:g} t shipped against {ordered:g} t "
                                                     "ordered.", cp["shipment_sid"])], "We shipped short. Open a work item for dispatch.")
        else:
            self.internal("logistics", 0.0, [self.ev(f"Our dispatch record shows the full {shipped or 0:g} t left the plant "
                                                     f"({ordered or 0:g} t ordered).", cp["shipment_sid"])], "We shipped the full quantity.")

    def internal_coa(self) -> None:
        cp = self.cp
        if cp.get("coa"):
            self.internal("logistics", 0.6, [self.ev(f"Certificate {cp['coa']} for this delivery was issued on "
                                                     f"{cp.get('coa_issued_on')} and is on file, so the lot was tested and "
                                                     "certified; the certificate did not reach the customer.", None)],
                          "Resend the certificate and check the dispatch step.")
        else:
            self.internal("quality_release", 0.8, [self.ev("No certificate of analysis is on file for this delivery.", None)],
                          "Issue the certificate and check the release step.", 2)

    def internal_sds(self) -> None:
        cp = self.cp
        lang, country, sds = cp.get("sds_language"), cp.get("site_country"), cp.get("sds")
        need = SDS_LANGUAGES.get(country or "")
        if lang and need and lang not in need:
            prior, signals = 0.8, 2
            text = f"The delivery to {cp.get('site')} ({country}) went with SDS {sds} in '{lang}', not in '{'/'.join(sorted(need))}'."
        elif lang and need:
            prior, signals = 0.3, 0
            text = (f"The SDS on file ({sds}, '{lang}') matches the delivery country ({country}); the copy that travelled "
                    "may differ.")
        else:
            prior, signals = 0.6, 1
            text = (f"The delivery to {country} went with SDS {sds} in '{lang}'. The graph holds no SDS in the local "
                    f"language for {country}.")
        self.internal("stewardship", prior, [self.ev(text, None)], "Send the right SDS and check the stewardship step.", signals)

    def internal_billing(self) -> None:
        cp, base = self.cp, self.inv.get("invoice_baseline") or {}
        amount, qty, price = cp.get("invoice_eur"), cp.get("quantity"), cp.get("unit_price")
        if not (amount and qty and price):
            self.internal("billing", 0.5, [self.ev("The invoice or the order price is missing from the records.", None)],
                          "Check the price against the contract.")
            return
        expected = qty * price
        gap = amount / expected - 1
        evidence = [self.ev(f"Invoice {cp.get('invoice')} is {eur(amount)}; {qty:g} t at the order price of {eur(price)}/t is "
                            f"{eur(expected)}, a gap of {gap:+.1%}.", cp["shipment_sid"])]
        unusual = bool(base) and abs(gap) > base["p90_gap"]
        if base:
            evidence.append(self.ev(f"Across {base['invoices']:,} invoices the usual gap is {base['median_gap']:.1%}, and 9 in "
                                    f"10 are within {base['p90_gap']:.1%}.", None))
        self.internal("billing", 0.8 if unusual else 0.5, evidence,
                      "Check the price against the contract and issue a credit note if we overcharged.", 2 if unusual else 1)

    # ---------- hauliers ----------

    def carrier_quality(self) -> None:
        cp = self.cp
        sibs = self.same_fault_siblings()
        carriers = Counter(s["carrier"] for s in sibs)
        n = len({s["code"] for s in sibs})
        name, top = carriers.most_common(1)[0]
        concentrated = n >= 3 and top / n >= 0.7 and name == cp["carrier"]
        evidence = [self.ev(f"{n} complaints about the same fault came through {len(carriers)} different hauliers "
                            f"(most from one: {name}, {top}).", None) if n >= 3 else
                    self.ev("Only this complaint reports the fault, so the graph cannot compare hauliers.", None)]
        failed_lots = sorted({f["lot"] for f in self.inv.get("release_fails", [])})
        if failed_lots:
            evidence.append(self.ev(f"{len(failed_lots)} lot(s) on this delivery failed release testing before loading, so the "
                                    "fault was there before transport.", None))
        prior = 0.6 if concentrated else 0.05 if (failed_lots or n >= 3) else 0.2
        bulk = any(m in (cp.get("carrier_mode") or "") for m in BULK_MODES)
        self.add(sid=cp["carrier_sid"], role="carrier", name=cp["carrier"], prior=prior, evidence=evidence,
                 decision="contact" if concentrated or bulk else "cleared", confidence=0.88,
                 reason=("Complaints concentrate on this haulier." if concentrated else
                         "Graph mostly clears transport. One call to rule out a dirty tank and check loads in transit." if bulk else
                         "Packed goods, and the fault was already there; transport cannot explain it."))

    def carrier_transport(self) -> None:
        cp = self.cp
        prior = CARRIER_BASE.get(self.category, 0.2)
        record, lift = self.carrier_record()
        evidence = [record] if record else []
        if lift is not None:
            prior += 0.2 if lift >= 1.5 else -0.1 if lift <= 0.7 else 0.0
        if self.category == "delay" and (self.inv.get("delay_events") or (self.late_days or 0) > 0):
            evidence.append(self.ev(f"The delivery left the plant {max(self.late_days or 0, 0)} days late, so the delay started "
                                    "before transport.", cp["shipment_sid"]))
            prior = 0.0
        elif self.category == "delay" and cp.get("late") is False:
            evidence.append(self.ev(f"Our delivery record does not mark {cp['shipment']} as late; the proof of delivery will "
                                    "settle it.", cp["shipment_sid"]))
            prior = min(prior, 0.3)
        if self._shipped_short:
            evidence.append(self.ev("We shipped short, so the haulier delivered what it was given.", cp["shipment_sid"]))
            prior = 0.05
        prior = round(max(prior, 0.0), 2)
        call = prior >= 0.3
        self.add(sid=cp["carrier_sid"], role="carrier", name=cp["carrier"], prior=prior, evidence=evidence,
                 decision="contact" if call else "cleared", confidence=0.8,
                 reason=(f"The fault arose between loading and delivery, which {cp['carrier']} controls. Ask for its records."
                         if call else "The records place the fault outside transport."))

    # ---------- customers ----------

    def customers(self) -> None:
        top = self.radius.get("top_customers") or []
        complainers = len({s["customer"] for s in self.same_fault_siblings()})
        if complainers >= 3:
            e = self.ev(f"{complainers} different customers reported the same fault in the same weeks, so misuse at one site "
                        "is unlikely.")
        elif self.inv.get("release_fails"):
            e = self.ev("The lots failed release testing before they shipped, so customer handling did not cause the fault.")
        else:
            e = self.ev("Only one customer has reported the fault; the recall radius shows who else holds the same lots.")
        for c in top[: self.max_customers]:
            self.add(sid=c["sid"], role="customer", name=c["name"], prior=0.0, evidence=[e], decision="contain",
                     reason=f"Largest exposure: {c['lots']} affected lots in {c['shipments']} deliveries. Ask about stock on hand.")

    # ---------- what the dashboard shows ----------

    def hops(self) -> list[dict]:
        cp, inv = self.cp, self.inv
        lots = inv.get("lots", [])
        fails = {f["lot"]: f for f in inv.get("release_fails", [])}

        def hop(label: str, code, detail: str = "", sid: str | None = None) -> dict:
            return {"label": label, "code": code or "n/a", "detail": detail, "sid": sid}

        def lot_hop(code: str | None = None) -> dict:
            lot = next((x for x in lots if x["code"] == code), lots[0])
            detail = ", ".join(x for x in [lot.get("grade"), f"made {lot.get('produced_on')}"] if x)
            if lot["code"] in fails:
                f = fails[lot["code"]]
                detail += f"; failed release for {f['parameter'].lower()}"
            if lot.get("concession"):
                detail += "; released under concession"
            if len(lots) > 1:
                detail += f". {len(lots)} lots on this delivery"
            return hop("Finished lot", lot["code"], detail, lot["sid"])

        h = [hop("Complaint", cp["code"], f"{cp['customer']} ({cp['country']}): {cp['text']}", cp["sid"]),
             hop("Delivery", cp["shipment"], f"Shipped {cp['shipped_on']} by {cp['carrier']} ({cp.get('carrier_mode')})",
                 cp["shipment_sid"])]
        events = inv.get("delay_events", [])
        alarms = inv.get("lot_alarms", [])
        if self.category == "quality" and self.failed_raw:
            r = self.failed_raw[0]
            h.append(lot_hop(r["lot"]))
            if r.get("mid_lot"):
                h.append(hop("Intermediate lot", r["mid_lot"],
                             f"Selectivity {r['mid_selectivity']}%" if r.get("mid_selectivity") else "", r.get("mid_sid")))
            h.append(hop(f"Raw {(r.get('substance') or 'material').lower()} lot", r["raw_lot"],
                         f"{r.get('parameter')} {num(r.get('value'), r.get('unit') or '')}: {r.get('result')}", r["raw_sid"]))
            h.append(hop("Supplier site", r["site"], r.get("incident") or r.get("site_kind") or "", r["site_sid"]))
            h.append(hop("Supplier", r["supplier"], r.get("supplier_country") or "", r["supplier_sid"]))
        elif self.category == "delay" and events:
            e = events[0]
            h.append(hop("Sales order", cp.get("order_code"), f"Requested {cp.get('requested_on')}, shipped {cp.get('shipped_on')}"))
            h.append(hop("Plant alarm", e["code"], e["name"], e["sid"]))
            if e.get("work_order"):
                h.append(hop("Work order", e["work_order"],
                             f"Deferred: {e['deferral_reason']}" if e.get("deferred") else f"Planned {e.get('planned_on')}"))
            if e.get("tag"):
                h.append(hop("Equipment", e["tag"], e.get("equipment") or "", e.get("equipment_sid")))
        elif self.category in ("quality", "other") and alarms and lots:
            a = alarms[0]
            h.append(lot_hop(a.get("lot")))
            dev = next((d for d in inv.get("deviations", []) if d.get("alarm_sid") == a["sid"]), None)
            if dev:
                h.append(hop("Deviation", dev["code"], dev["name"]))
            h.append(hop("Plant alarm", a["code"], a["name"], a["sid"]))
            if a.get("tag"):
                h.append(hop("Equipment", a["tag"], a.get("equipment") or "", a.get("equipment_sid")))
        else:
            if lots:
                h.append(lot_hop())
            extra = {
                "billing": hop("Invoice", cp.get("invoice"), eur(cp.get("invoice_eur"))),
                "coa": hop("Certificate of analysis", cp.get("coa") or "none on file",
                           f"Issued {cp['coa_issued_on']}" if cp.get("coa_issued_on") else ""),
                "sds": hop("Safety data sheet", cp.get("sds"), f"Language '{cp.get('sds_language')}', site in {cp.get('site_country')}"),
                "quantity": hop("Sales order", cp.get("order_code"), f"Ordered {cp.get('ordered_qty') or 0:g} t, shipped "
                                                                     f"{cp.get('quantity') or 0:g} t"),
                "delay": hop("Sales order", cp.get("order_code"), f"Requested {cp.get('requested_on')}, shipped {cp.get('shipped_on')}"),
            }.get(self.category, hop("Haulier", cp["carrier"], cp.get("carrier_mode") or "", cp["carrier_sid"]))
            h.append(extra)
        return h

    def radius_view(self) -> dict:
        r, cp = self.radius, self.cp
        if r.get("anchor") == "raw":
            material = (self.failed_raw[0].get("substance") or "raw material").lower()
            mid = (r.get("mid_substances") or ["intermediate"])[0].lower()
            stats = [(r["raw_lots"], "suspect raw lots"), (f"{r['raw_tonnes'] or 0:,.0f} t", material),
                     (r["mid_lots"], f"{mid} lots"), (r["finished_lots"], "finished lots"), (r["shipments"], "deliveries"),
                     (r["customers"], "customers"), (r["countries"], "countries"), (eur_short(r["invoiced_eur"]), "invoiced")]
            message = (f"{r['raw_lots']} raw lots ({r['raw_tonnes'] or 0:,.0f} t) -> {r['mid_lots']} {mid} lots -> "
                       f"{r['finished_lots']} finished lots -> {r['shipments']} deliveries -> {r['customers']} customers in "
                       f"{r['countries']} countries, {eur(r['invoiced_eur'])} invoiced")
            title = "Recall radius"
        elif r.get("anchor") == "plant":
            stats = [(r["finished_lots"], "lots hit by the plant event"), (r["shipments"], "deliveries"),
                     (r["customers"], "customers"), (r["countries"], "countries"), (eur_short(r["invoiced_eur"]), "invoiced")]
            message = (f"{r['finished_lots']} lots from the same plant event -> {r['shipments']} deliveries -> "
                       f"{r['customers']} customers in {r['countries']} countries, {eur(r['invoiced_eur'])} invoiced")
            title = "Recall radius"
        elif self.category == "delay" and self.inv.get("delay_events"):
            e = self.inv["delay_events"][0]
            outage = days_between(e.get("started_at"), e.get("ended_at"))
            stats = [(e.get("orders", 0), "orders delayed"), (e.get("customers", 0), "customers"),
                     (eur_short(e.get("penalty_eur")), "contract penalties")] + ([(outage, "days of outage")] if outage else [])
            message = f"The same event delayed {e.get('orders', 0)} orders, {eur(e.get('penalty_eur'))} in penalties"
            title = "Same cause, other orders"
        else:
            same = sum(x["complaints"] for x in self.inv.get("same_fault_carriers", []))
            stats = [(1, "delivery"), (f"{cp.get('quantity') or 0:g} t", "on the delivery"),
                     (eur_short(cp.get("invoice_eur")), "invoiced"), (same, "complaints of this kind")]
            message = f"One delivery, {eur(cp.get('invoice_eur'))} invoiced; {same} complaints of this kind in the graph"
            title = "Scope"
        return {"title": title, "stats": [{"value": f"{v:,}" if isinstance(v, int) else str(v), "label": label}
                                          for v, label in stats], "message": message}

    def not_called(self) -> str:
        called = {s.sid for s in self.suspects if s.decision in CALL}
        parts = []
        other_carriers = [c for c in self.radius.get("carriers", []) if c["sid"] not in called]
        if self.category == "quality" and other_carriers:
            why = "graph shows no shared carrier" if len(self.same_fault_siblings()) >= 3 else "not on the complaint delivery"
            parts.append(f"{len(other_carriers)} other hauliers ({why})")
        if self.radius.get("customers"):
            contained = sum(1 for s in self.suspects if s.role == "customer" and s.decision == "contain")
            parts.append(f"{self.radius['customers'] - contained} other customers (written notice only)")
        cleared = [s.name for s in self.suspects if s.decision == "cleared"]
        if cleared:
            parts.append("cleared by the records: " + ", ".join(cleared))
        tickets = [s.name for s in self.suspects if s.decision == "ticket"]
        if tickets:
            parts.append("work item, not a call: " + ", ".join(tickets))
        if not parts:
            return "Every party the records cannot clear is being called."
        lead = "Not called: " if called else "Nobody needs a call; the records explain this complaint. "
        return lead + "; ".join(parts) + "."
