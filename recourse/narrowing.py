"""Graph-first narrowing: rank who could be at fault before anyone is called.

The idea: compare the faulty units with good ones. Whatever the faulty units share
and the good ones do not is the suspect. Only parties the graph cannot clear get a
call. Containment calls (who still holds stock) are a separate, smaller list.
"""
from __future__ import annotations

from collections import Counter

from .models import Evidence, Suspect


def _ppm(x) -> str:
    return f"{x:.1f} ppm" if isinstance(x, (int, float)) else "n/a"


def narrow(inv: dict, max_customers: int = 2) -> list[Suspect]:
    cp = inv["complaint"]
    path = inv["path"]
    suspects: list[Suspect] = []
    n = 0

    def ev(summary: str, ref: str | None = None) -> Evidence:
        nonlocal n
        n += 1
        return Evidence(id=f"G{n}", summary=summary, source="graph", ref=ref)

    # 1. Supplier: did the raw lots behind the complaint fail where the same site's other lots passed?
    failed = [r for r in path if r.get("result") == "fail"]
    if path:
        top = path[0]
        base = {b["result"]: b for b in inv.get("site_baseline", [])}
        others = inv.get("other_sites", [])
        evidence = []
        prior = 0.15
        if failed:
            vals = sorted({r["value"] for r in failed if r.get("value") is not None})
            evidence.append(ev(f"{len({r['raw_lot'] for r in failed})} raw ethylene lots behind this complaint failed incoming "
                               f"testing for acetylene ({_ppm(min(vals))} to {_ppm(max(vals))}).", failed[0]["raw_sid"]))
            prior = 0.6
        if base.get("pass") and base.get("fail"):
            evidence.append(ev(f"Same site, same weeks: {base['pass']['lots']} lots passed at {_ppm(base['pass']['avg_value'])} on average; "
                               f"{base['fail']['lots']} failed at {_ppm(base['fail']['avg_value'])}.", top["site_sid"]))
            prior += 0.15
        if others and all(o["fails"] == 0 for o in others):
            evidence.append(ev("Ethylene from the other crackers in the same weeks passed every test ("
                               + ", ".join(f"{o['site']} {o['lots']} lots" for o in others) + ").", None))
            prior += 0.05
        if top.get("incident"):
            evidence.append(ev(f"The graph records an incident at {top['site']}: {top['incident']}.", top["site_sid"]))
            prior += 0.05
        suspects.append(Suspect(sid=top["supplier_sid"], role="supplier", name=top["supplier"], prior=min(prior, 0.9),
                                evidence=evidence, decision="contact",
                                reason="Faulty lots share one source that good lots do not. Ask for the incident record and lab data."))

    # 2. Hauliers: do the complaints share one carrier?
    sibs = [x for x in inv.get("siblings", []) if x.get("text") == cp["text"]]  # same fault only
    carriers = Counter(s["carrier"] for s in sibs)
    complaints = len({s["code"] for s in sibs})
    if carriers:
        name, top_n = carriers.most_common(1)[0]
        concentrated = top_n / max(complaints, 1) >= 0.7
        e = ev(f"{complaints} complaints about the same fault came through {len(carriers)} different hauliers "
               f"(most from one: {name}, {top_n}).", None)
        prior = 0.6 if concentrated else 0.05
        suspects.append(Suspect(sid=cp["carrier_sid"], role="carrier", name=cp["carrier"], prior=prior, evidence=[e],
                                decision="contact",
                                reason=("Complaints concentrate on this haulier." if concentrated else
                                        "Graph mostly clears transport. One call to rule out a dirty tank car and check loads in transit.")))

    # 3. Norvane's own plant: alarms on the lots, and failed material that was still used
    alarms = inv.get("plant_alarms", [])
    gap = inv.get("incoming_qc_gap", [])
    ev_int = []
    prior = 0.05
    ev_int.append(ev("No plant alarm is linked to the finished lots in this complaint." if not alarms else
                     f"{len(alarms)} plant alarms are linked to these lots.", None))
    if alarms:
        prior += 0.4
    if gap:
        ev_int.append(ev(f"{len(gap)} raw lots failed incoming testing but were still used to make ethylene oxide. "
                         "The incoming QC control did not stop them.", "control:incoming_qc"))
        prior += 0.1
    suspects.append(Suspect(sid="internal:norvane_incoming_qc", role="internal", name="Norvane incoming quality control",
                            prior=prior, evidence=ev_int, decision="ticket",
                            reason="Internal team: open a work item, do not phone."))

    # 4. Customers: many customers, same fault, different hauliers -> not customer misuse. Contact the top ones for containment.
    customers_complaining = len({x["customer"] for x in sibs})
    e = ev(f"{customers_complaining} different customers reported the same fault in the same weeks, so misuse at one site is unlikely.")
    for c in inv.get("radius_customers", [])[:max_customers]:
        suspects.append(Suspect(sid=c["sid"], role="customer", name=c["name"], prior=0.0, evidence=[e], decision="contain",
                                reason=f"Largest exposure: {c['lots']} affected lots in {c['shipments']} deliveries. Ask about stock on hand."))
    return suspects


def not_contacted_summary(inv: dict, suspects: list[Suspect]) -> str:
    contacted = {s.sid for s in suspects if s.decision in ("contact", "contain")}
    carriers = [c for c in inv.get("radius_carriers", []) if c["sid"] not in contacted]
    customers = inv.get("radius", {}).get("customers", 0) - sum(1 for s in suspects if s.role == "customer")
    return (f"Not called: {len(carriers)} other hauliers (graph shows no shared carrier) and "
            f"{customers} other customers (written notice only).")
