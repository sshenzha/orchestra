"""TuringDB access: a fixed query library for the case runner, plus a fixture fallback.

Every question the case asks is one method here, so the model never writes free Cypher
on stage. `investigate()` gathers the facts for any complaint into one plain dict; the
narrowing step reasons over that dict. If TuringDB is down, `FixtureGraph` serves the
same dict from data/fixtures/<complaint>.json (made with scripts/snapshot_fixture.py).

Notes for TuringDB 3.1 (checked against petrochem_ops):
- `round(x, 2)` and `LIMIT $param` are not supported; round and slice in Python.
- An unknown label or property returns 0 rows, not an error.
- `sum(DISTINCT x)` drops equal amounts, so totals are added up in Python.
- Pass values as parameters ($code), never format them into the query.
"""
from __future__ import annotations

import json
import re
import statistics
import threading
import time
from collections import defaultdict
from collections.abc import Callable
from datetime import date, timedelta
from typing import Any

from .config import ROOT, Settings

FIXTURES = ROOT / "data" / "fixtures"
WINDOW_DAYS = 45  # "same weeks" when comparing a failed raw lot with its neighbours
CACHE_TTL_S = 600

# Norvane's own teams: who gets the work item when the fault is internal. Role and step codes are graph codes.
TEAMS: dict[str, dict[str, str]] = {
    "incoming_qc": {"name": "Norvane incoming quality control", "role": "lab_analyst", "step": "p2p_receive"},
    "quality_release": {"name": "Norvane quality release", "role": "qp_release", "step": "qr_release"},
    "plant_ops": {"name": "Norvane plant operations", "role": "process_eng", "step": "cc_investigate"},
    "maintenance": {"name": "Norvane maintenance and reliability", "role": "maint_planner", "step": "maint_schedule"},
    "logistics": {"name": "Norvane logistics and dispatch", "role": "logistics_coord", "step": "o2c_ship"},
    "stewardship": {"name": "Norvane product stewardship", "role": "reg_affairs", "step": "ps_sds_send"},
    "billing": {"name": "Norvane billing", "role": "credit_controller", "step": "o2c_invoice"},
}
SUPERVISOR_ROLE = "mgr_quality"


def _rows(df) -> list[dict[str, Any]]:
    """DataFrame -> list of dicts with plain Python values (NaN and NA become None)."""
    out = []
    for rec in df.to_dict(orient="records"):
        clean = {}
        for k, v in rec.items():
            key = k.split(".", 1)[-1] if "." in k and " " not in k else k
            try:
                if v != v:  # NaN
                    v = None
            except Exception:  # noqa: BLE001  pandas NA raises on comparison
                v = None
            if hasattr(v, "item"):
                v = v.item()
            clean[key] = v
        out.append(clean)
    return out


def _window(around: str, days: int = WINDOW_DAYS) -> dict[str, str]:
    d = date.fromisoformat(around[:10])
    return {"start": str(d - timedelta(days=days)), "end": str(d + timedelta(days=days))}


def summarise_forward(rows: list[dict]) -> dict:
    """Aggregate (lot, shipment, customer) rows into the recall radius, counting each invoice once."""
    shipments: dict[str, dict] = {}
    customers: dict[str, dict] = {}
    carriers: dict[str, dict] = {}
    lots: set[str] = set()
    for r in rows:
        lots.add(r["lot"])
        shipments.setdefault(r["shipment"], r)
        c = customers.setdefault(r["customer_sid"], {"sid": r["customer_sid"], "name": r["customer"], "country": r["country_code"],
                                                     "size": r.get("size"), "lots": set(), "shipments": set()})
        c["lots"].add(r["lot"])
        c["shipments"].add(r["shipment"])
        k = carriers.setdefault(r["carrier_sid"], {"sid": r["carrier_sid"], "name": r["carrier"], "mode": r["mode"], "shipments": set()})
        k["shipments"].add(r["shipment"])
    invoiced = defaultdict(float)
    for sh in shipments.values():
        invoiced[sh["customer_sid"]] += sh.get("invoice_eur") or 0.0
    top = sorted(customers.values(), key=lambda c: (-len(c["lots"]), -len(c["shipments"]), c["name"]))
    return {
        "finished_lots": len(lots),
        "shipments": len(shipments),
        "shipment_sids": sorted(shipments),
        "customers": len(customers),
        "countries": len({r["country"] for r in rows}),
        "invoiced_eur": round(sum(invoiced.values()), 2),
        "carriers": sorted(({**k, "shipments": len(k["shipments"])} for k in carriers.values()), key=lambda k: -k["shipments"]),
        "top_customers": [{**c, "lots": len(c["lots"]), "shipments": len(c["shipments"]), "invoiced_eur": round(invoiced[c["sid"]], 2)}
                          for c in top[:10]],
    }


def match_complaint(rows: list[dict], delivery: str, spoken: str) -> str | None:
    """Complaint for a delivery code, else the newest one whose customer the caller named."""
    if delivery:
        hit = [r for r in rows if (r.get("shipment") or "").upper() == delivery.upper()]
        if hit:
            return hit[0]["code"]
    low = (spoken or "").lower()
    hit = [r for r in rows if r.get("customer") and r["customer"].lower() in low]
    if not hit:  # "Brennmoor" alone should still find "Brennmoor PET"
        hit = [r for r in rows if r.get("customer") and r["customer"].lower().split()[0] in low.split()]
    # Prefer complaints whose text matches what was said ("yellow" -> "Yellowish colour"), then the newest.
    said = {w[:5] for w in re.findall(r"[a-z]{4,}", low)}
    hit.sort(key=lambda r: (len(said & {w[:5] for w in re.findall(r"[a-z]{4,}", (r.get("text") or "").lower())}),
                            str(r.get("received_on") or "")), reverse=True)
    return hit[0]["code"] if hit else None


class GraphClient:
    live = True

    def __init__(self, settings: Settings):
        from turingdb import TuringDB

        self.settings = settings
        self.db = TuringDB(host=settings.turingdb_host, port=settings.turingdb_port)
        self.db.set_graph(settings.graph)
        # One connection serves every case, and a change (new_change ... checkout) is connection state.
        self.lock = threading.RLock()
        self._cache: dict[str, tuple[float, Any]] = {}

    def q(self, cypher: str, params: dict | None = None) -> list[dict[str, Any]]:
        with self.lock:
            df = self.db.query(cypher, params) if params else self.db.query(cypher)
        return _rows(df)

    def _cached(self, key: str, make: Callable[[], Any]) -> Any:
        hit = self._cache.get(key)
        if hit and time.monotonic() - hit[0] < CACHE_TTL_S:
            return hit[1]
        value = make()
        self._cache[key] = (time.monotonic(), value)
        return value

    # ---------- graph-wide facts, cached ----------

    def complaints(self) -> list[dict]:
        return self._cached("complaints", lambda: self.q(
            """MATCH (cp:Complaint)-[:FROM_CUSTOMER]->(cu:Customer), (cp)-[:ABOUT_SHIPMENT]->(sh:Shipment)
               RETURN cp.code AS code, cp.text AS text, cp.received_on AS received_on, cu.name AS customer,
                      sh.code AS shipment
               ORDER BY code"""))

    def find_complaint(self, delivery: str = "", spoken: str = "") -> str | None:
        return match_complaint(self.complaints(), delivery, spoken)

    def carrier_volumes(self) -> list[dict]:
        return self._cached("carrier_volumes", lambda: self.q(
            "MATCH (sh:Shipment)-[:BY_CARRIER]->(ca:Carrier) RETURN ca.sid AS sid, ca.name AS name, count(sh) AS shipments"))

    def invoice_baseline(self) -> dict:
        """How far invoices usually sit from quantity x order price, so one invoice can be judged against the rest."""
        def make() -> dict:
            rows = self.q("""MATCH (i:Invoice)-[:BILLS]->(sh:Shipment)-[:FULFILS]->(ol:OrderLine)
                             RETURN i.amount AS amount, sh.quantity AS qty, ol.unit_price AS price""")
            gaps = sorted(abs(r["amount"] / (r["qty"] * r["price"]) - 1) for r in rows if r["qty"] and r["price"] and r["amount"])
            if not gaps:
                return {}
            return {"invoices": len(gaps), "median_gap": round(statistics.median(gaps), 4),
                    "p90_gap": round(gaps[int(len(gaps) * 0.9)], 4)}
        return self._cached("invoice_baseline", make)

    def employee_in_role(self, role: str) -> dict | None:
        def make():
            rows = self.q("MATCH (r:Role {code: $role})<-[:HAS_ROLE]-(e:Employee) RETURN e.sid AS sid, e.name AS name "
                          "ORDER BY sid LIMIT 1", {"role": role})
            return rows[0] if rows else None
        return self._cached(f"role:{role}", make)

    def same_fault_by_carrier(self, text: str) -> list[dict]:
        return self._cached(f"fault:{text}", lambda: self.q(
            """MATCH (cp:Complaint {text: $text})-[:ABOUT_SHIPMENT]->(:Shipment)-[:BY_CARRIER]->(ca:Carrier)
               RETURN ca.sid AS sid, ca.name AS name, count(cp) AS complaints""", {"text": text}))

    # ---------- the complaint and what was on the delivery ----------

    def complaint(self, code: str) -> dict | None:
        rows = self.q(
            """MATCH (cp:Complaint {code: $code})-[:FROM_CUSTOMER]->(cu:Customer),
                     (cp)-[:ABOUT_SHIPMENT]->(sh:Shipment)-[:BY_CARRIER]->(ca:Carrier)
               OPTIONAL MATCH (cu)-[:MANAGED_BY]->(am:Employee)
               OPTIONAL MATCH (i:Invoice)-[:BILLS]->(sh)
               OPTIONAL MATCH (sh)-[:FULFILS]->(ol:OrderLine)<-[:HAS_LINE]-(so:SalesOrder)
               OPTIONAL MATCH (sh)-[:SHIPPED_FROM]->(pl:Plant)
               OPTIONAL MATCH (sh)-[:DELIVERED_TO]->(cs:CustomerSite)
               OPTIONAL MATCH (sh)-[:WITH_SDS]->(sds:SDS)
               OPTIONAL MATCH (sh)-[:HAS_COA]->(coa:CertificateOfAnalysis)
               RETURN cp.sid AS sid, cp.code AS code, cp.text AS text, cp.received_on AS received_on, cp.status AS status,
                      cu.sid AS customer_sid, cu.name AS customer, cu.country AS country, cu.size AS customer_size,
                      sh.sid AS shipment_sid, sh.code AS shipment, sh.shipped_on AS shipped_on, sh.late AS late,
                      sh.quantity AS quantity, ca.sid AS carrier_sid, ca.name AS carrier, ca.mode AS carrier_mode,
                      am.name AS account_manager, i.code AS invoice, i.amount AS invoice_eur,
                      so.code AS order_code, so.otif_penalty_eur AS order_penalty_eur, ol.quantity AS ordered_qty,
                      ol.unit_price AS unit_price, ol.requested_on AS requested_on,
                      pl.sid AS plant_sid, pl.name AS plant, cs.name AS site, cs.country AS site_country,
                      sds.code AS sds, sds.language AS sds_language, sds.jurisdiction AS sds_jurisdiction,
                      coa.code AS coa, coa.issued_on AS coa_issued_on""",
            {"code": code},
        )
        return rows[0] if rows else None

    def lots(self, code: str) -> list[dict]:
        return self.q(
            """MATCH (:Complaint {code: $code})-[:ABOUT_SHIPMENT]->(:Shipment)-[:CARRIES_LOT]->(l:Lot)
               OPTIONAL MATCH (l)-[:OF_GRADE]->(g:ProductGrade)
               RETURN DISTINCT l.sid AS sid, l.code AS code, l.produced_on AS produced_on, l.concession AS concession,
                      g.name AS grade
               ORDER BY code""",
            {"code": code},
        )

    def release_fails(self, lot_sids: list[str]) -> list[dict]:
        return self.q(
            """MATCH (l:Lot)-[:HAS_RESULT]->(r:LabResult {kind: "release"})
               WHERE l.sid IN $lots AND r.status = "fail"
               OPTIONAL MATCH (r)-[:AGAINST_SPEC]->(sp:SpecLimit)
               RETURN l.sid AS lot_sid, l.code AS lot, r.parameter AS parameter, r.value AS value, r.unit AS unit,
                      sp.limit_low AS limit_low, sp.limit_high AS limit_high""",
            {"lots": lot_sids},
        )

    def deviations(self, lot_sids: list[str]) -> list[dict]:
        return self.q(
            """MATCH (d:Deviation)-[:ON_LOT]->(l:Lot) WHERE l.sid IN $lots
               OPTIONAL MATCH (d)-[:CAUSED_BY]->(a:AlarmEvent)
               RETURN DISTINCT d.code AS code, d.name AS name, d.severity AS severity, l.code AS lot,
                      a.sid AS alarm_sid, a.code AS alarm""",
            {"lots": lot_sids},
        )

    def lot_alarms(self, lot_sids: list[str]) -> list[dict]:
        return self.q(
            """MATCH (a:AlarmEvent)-[:AFFECTED]->(l:Lot) WHERE l.sid IN $lots
               OPTIONAL MATCH (a)-[:ON_SENSOR]->(:Sensor)<-[:HAS_SENSOR]-(e:Equipment)
               RETURN DISTINCT a.sid AS sid, a.code AS code, a.name AS name, a.cause AS cause, a.started_at AS started_at,
                      a.ended_at AS ended_at, l.code AS lot, e.sid AS equipment_sid, e.tag AS tag, e.name AS equipment""",
            {"lots": lot_sids},
        )

    def nonconformances(self, code: str) -> list[dict]:
        return self.q(
            """MATCH (n:NonConformance)-[:RAISED_FROM]->(:Complaint {code: $code})
               OPTIONAL MATCH (n)-[:ROOT_CAUSE_AT]->(site:SupplierSite)
               RETURN n.code AS code, n.root_cause AS root_cause, n.status AS status, site.sid AS site_sid""",
            {"code": code},
        )

    # ---------- upstream: raw materials and their suppliers ----------

    def upstream(self, lot_sids: list[str]) -> list[dict]:
        """Raw lots behind the finished lots, through an intermediate lot or directly, with incoming results."""
        tail = """-[:SHIPPED_FROM]->(site:SupplierSite)<-[:HAS_SITE]-(s:Supplier)
               OPTIONAL MATCH (r)-[:OF_SUBSTANCE]->(sb:Substance)
               OPTIONAL MATCH (r)-[:HAS_RESULT]->(lr:LabResult {kind: "incoming"})
               RETURN DISTINCT l.code AS lot, l.sid AS lot_sid, {mid}
                      r.code AS raw_lot, r.sid AS raw_sid, sb.name AS substance, r.quantity AS tonnes,
                      r.received_on AS received_on, lr.parameter AS parameter, lr.value AS value, lr.unit AS unit,
                      lr.status AS result, site.sid AS site_sid, site.name AS site, site.kind AS site_kind,
                      site.incident AS incident, s.sid AS supplier_sid, s.name AS supplier, s.country AS supplier_country"""
        via = self.q(
            "MATCH (l:Lot)-[:CONSUMED]->(m:IntermediateLot)-[:CONSUMED]->(r:RawMaterialLot) WHERE l.sid IN $lots "
            "MATCH (r)" + tail.replace("{mid}", "m.code AS mid_lot, m.sid AS mid_sid, m.selectivity AS mid_selectivity,"),
            {"lots": lot_sids},
        )
        direct = self.q(
            "MATCH (l:Lot)-[:CONSUMED]->(r:RawMaterialLot) WHERE l.sid IN $lots "
            "MATCH (r)" + tail.replace("{mid}", ""),
            {"lots": lot_sids},
        )
        rows = via + [{**r, "mid_lot": None, "mid_sid": None, "mid_selectivity": None} for r in direct]
        return sorted(rows, key=lambda r: (r["result"] != "fail", r["raw_lot"], r["lot"]))

    def same_site_failed(self, site_sid: str, around: str) -> list[str]:
        rows = self.q(
            """MATCH (r:RawMaterialLot)-[:SHIPPED_FROM]->(:SupplierSite {sid: $site}),
                     (r)-[:HAS_RESULT]->(:LabResult {kind: "incoming", status: "fail"})
               WHERE r.received_on >= $start AND r.received_on <= $end
               RETURN DISTINCT r.sid AS sid""",
            {"site": site_sid, **_window(around)},
        )
        return [r["sid"] for r in rows]

    def site_baseline(self, site_sid: str, around: str) -> list[dict]:
        """Failed vs good: incoming results for every lot from the same site in the same weeks."""
        return self.q(
            """MATCH (r:RawMaterialLot)-[:SHIPPED_FROM]->(site:SupplierSite {sid: $site})
               WHERE r.received_on >= $start AND r.received_on <= $end
               MATCH (r)-[:HAS_RESULT]->(lr:LabResult {kind: "incoming"})
               RETURN lr.status AS result, count(DISTINCT r) AS lots, avg(lr.value) AS avg_value,
                      min(lr.value) AS min_value, max(lr.value) AS max_value""",
            {"site": site_sid, **_window(around)},
        )

    def other_sites_baseline(self, raw_sid: str, exclude_site: str, around: str) -> list[dict]:
        """The same raw material from other sites in the same weeks. Clean results there point at one source."""
        return self.q(
            """MATCH (r0:RawMaterialLot {sid: $raw})-[:OF_SUBSTANCE]->(sb:Substance)
               MATCH (r:RawMaterialLot)-[:OF_SUBSTANCE]->(sb), (r)-[:SHIPPED_FROM]->(site:SupplierSite)
               WHERE site.sid <> $exclude AND r.received_on >= $start AND r.received_on <= $end
               MATCH (r)-[:HAS_RESULT]->(lr:LabResult {kind: "incoming"})
               RETURN site.name AS site, count(DISTINCT r) AS lots, avg(lr.value) AS avg_value,
                      sum(CASE WHEN lr.status = "fail" THEN 1 ELSE 0 END) AS fails""",
            {"raw": raw_sid, "exclude": exclude_site, **_window(around)},
        )

    def qc_gap(self, raw_sids: list[str]) -> list[dict]:
        """Raw lots that failed incoming testing but were still consumed: a Norvane control gap."""
        return self.q(
            """MATCH (r:RawMaterialLot)-[:HAS_RESULT]->(lr:LabResult {kind: "incoming", status: "fail"})
               WHERE r.sid IN $raw
               MATCH (r)<-[:CONSUMED]-(m:Lot)
               RETURN r.code AS raw_lot, lr.value AS value, count(DISTINCT m) AS consumed_by""",
            {"raw": raw_sids},
        )

    def raw_totals(self, raw_sids: list[str]) -> dict:
        return self.q(
            """MATCH (r:RawMaterialLot) WHERE r.sid IN $raw
               OPTIONAL MATCH (r)-[:DELIVERED_UNDER]->(po:PurchaseOrder)
               RETURN count(DISTINCT r) AS raw_lots, sum(r.quantity) AS raw_tonnes, min(r.received_on) AS first_received,
                      max(r.received_on) AS last_received, collect(DISTINCT po.code) AS purchase_orders,
                      avg(po.unit_price) AS unit_price_eur_t""",
            {"raw": raw_sids},
        )[0]

    def lots_from_raw(self, raw_sids: list[str]) -> dict:
        mids = self.q(
            """MATCH (r:RawMaterialLot)<-[:CONSUMED]-(m:IntermediateLot) WHERE r.sid IN $raw
               OPTIONAL MATCH (m)-[:OF_SUBSTANCE]->(sb:Substance)
               RETURN count(DISTINCT m) AS mid_lots, collect(DISTINCT sb.name) AS mid_substances""",
            {"raw": raw_sids},
        )[0]
        lots = self.q(
            """MATCH (r:RawMaterialLot)<-[:CONSUMED*1..2]-(l:Lot) WHERE r.sid IN $raw AND NOT l:IntermediateLot
               RETURN DISTINCT l.sid AS sid""",
            {"raw": raw_sids},
        )
        return {**mids, "lot_sids": [r["sid"] for r in lots]}

    # ---------- plant events and forward reach ----------

    def lots_from_alarms(self, alarm_sids: list[str]) -> list[str]:
        """Finished lots hit by the same plant event: affected directly, or through a deviation it caused."""
        rows = self.q("MATCH (a:AlarmEvent)-[:AFFECTED]->(l:Lot) WHERE a.sid IN $a RETURN DISTINCT l.sid AS sid",
                      {"a": alarm_sids})
        rows += self.q("""MATCH (d:Deviation)-[:CAUSED_BY]->(a:AlarmEvent) WHERE a.sid IN $a
                          MATCH (d)-[:ON_LOT]->(l:Lot) RETURN DISTINCT l.sid AS sid""", {"a": alarm_sids})
        return sorted({r["sid"] for r in rows})

    def forward(self, lot_sids: list[str]) -> dict:
        rows = self.q(
            """MATCH (l:Lot)<-[:CARRIES_LOT]-(sh:Shipment)-[:BY_CARRIER]->(ca:Carrier),
                     (sh)-[:FULFILS]->(:OrderLine)<-[:HAS_LINE]-(:SalesOrder)-[:PLACED_BY]->(c:Customer)-[:IN_COUNTRY]->(co:Country)
               WHERE l.sid IN $lots
               OPTIONAL MATCH (i:Invoice)-[:BILLS]->(sh)
               RETURN DISTINCT l.sid AS lot, sh.sid AS shipment, i.amount AS invoice_eur, ca.sid AS carrier_sid,
                      ca.name AS carrier, ca.mode AS mode, c.sid AS customer_sid, c.name AS customer,
                      c.country AS country_code, c.size AS size, co.name AS country""",
            {"lots": lot_sids},
        )
        return summarise_forward(rows)

    def complaints_on(self, shipment_sids: list[str]) -> list[dict]:
        return self.q(
            """MATCH (sh:Shipment)<-[:ABOUT_SHIPMENT]-(cp:Complaint) WHERE sh.sid IN $ships
               MATCH (cp)-[:FROM_CUSTOMER]->(cu:Customer), (sh)-[:BY_CARRIER]->(ca:Carrier)
               OPTIONAL MATCH (i:Invoice)-[:BILLS]->(sh)
               RETURN DISTINCT cp.code AS code, cp.text AS text, cp.received_on AS received_on, cu.name AS customer,
                      ca.sid AS carrier_sid, ca.name AS carrier, sh.code AS shipment, i.amount AS invoice_eur
               ORDER BY received_on""",
            {"ships": shipment_sids},
        )

    def delay_events(self, code: str) -> list[dict]:
        """Plant events that held up this delivery: traced from the complaint, or recorded on its order."""
        sids = {r["sid"] for r in self.q("MATCH (:Complaint {code: $code})-[:TRACED_TO]->(a:AlarmEvent) RETURN a.sid AS sid",
                                         {"code": code})}
        sids |= {r["sid"] for r in self.q(
            """MATCH (:Complaint {code: $code})-[:ABOUT_SHIPMENT]->(:Shipment)-[:FULFILS]->(:OrderLine)
                     <-[:HAS_LINE]-(:SalesOrder)-[:DELAYED_BY]->(a:AlarmEvent) RETURN a.sid AS sid""", {"code": code})}
        if not sids:
            return []
        events = self.q(
            """MATCH (a:AlarmEvent) WHERE a.sid IN $a
               OPTIONAL MATCH (a)-[:CAUSED_BY]->(w:WorkOrder)
               OPTIONAL MATCH (a)-[:ON_SENSOR]->(:Sensor)<-[:HAS_SENSOR]-(e:Equipment)
               RETURN DISTINCT a.sid AS sid, a.code AS code, a.name AS name, a.cause AS cause, a.started_at AS started_at,
                      a.ended_at AS ended_at, w.code AS work_order, w.deferred AS deferred, w.deferral_reason AS deferral_reason,
                      w.planned_on AS planned_on, e.sid AS equipment_sid, e.tag AS tag, e.name AS equipment""",
            {"a": sorted(sids)},
        )
        for ev in events:
            ev.update(self.q(
                """MATCH (so:SalesOrder)-[:DELAYED_BY]->(:AlarmEvent {sid: $a}), (so)-[:PLACED_BY]->(c:Customer)
                   RETURN count(DISTINCT so) AS orders, count(DISTINCT c) AS customers, sum(so.otif_penalty_eur) AS penalty_eur""",
                {"a": ev["sid"]})[0])
            ev["deferrals"] = self.q(
                """MATCH (w:WorkOrder)-[:ON_EQUIPMENT]->(:Equipment {sid: $e}) WHERE w.deferred = true
                   RETURN count(w) AS n""", {"e": ev["equipment_sid"]})[0]["n"] if ev.get("equipment_sid") else 0
        return events

    # ---------- one call that gathers everything the case needs ----------

    def investigate(self, code: str) -> dict:
        return self._cached(f"inv:{code}", lambda: self._investigate(code))

    def _investigate(self, code: str) -> dict:
        cp = self.complaint(code)
        if not cp:
            raise LookupError(f"No complaint {code} in graph {self.settings.graph}")
        lots = self.lots(code)
        lot_sids = [lot["sid"] for lot in lots]
        path = self.upstream(lot_sids) if lot_sids else []
        alarms = self.lot_alarms(lot_sids) if lot_sids else []
        deviations = self.deviations(lot_sids) if lot_sids else []
        inv: dict[str, Any] = {
            "complaint": cp,
            "lots": lots,
            "path": path,
            "release_fails": self.release_fails(lot_sids) if lot_sids else [],
            "deviations": deviations,
            "lot_alarms": alarms,
            "nonconformances": self.nonconformances(code),
            "delay_events": self.delay_events(code),
            "same_fault_carriers": self.same_fault_by_carrier(cp["text"]),
            "carrier_volumes": self.carrier_volumes(),
            "invoice_baseline": self.invoice_baseline(),
            "employees": {role: self.employee_in_role(role) for role in {t["role"] for t in TEAMS.values()} | {SUPERVISOR_ROLE}},
            "supplier": {},
            "radius": {},
            "siblings": [],
            "source": "turingdb",
        }
        failed = [r for r in path if r.get("result") == "fail"]
        plant_alarms = sorted({a["sid"] for a in alarms} | {d["alarm_sid"] for d in deviations if d.get("alarm_sid")})
        forward_lots: list[str] = []
        if failed:
            first = failed[0]
            # Widen to every failed lot from the same site in the same weeks: that is the recall radius.
            suspect_raw = sorted({r["raw_sid"] for r in failed} | set(self.same_site_failed(first["site_sid"], first["received_on"])))
            from_raw = self.lots_from_raw(suspect_raw)
            forward_lots = from_raw.pop("lot_sids")
            inv["supplier"] = {
                "suspect_raw_sids": suspect_raw,
                "site_baseline": self.site_baseline(first["site_sid"], first["received_on"]),
                "other_sites": self.other_sites_baseline(first["raw_sid"], first["site_sid"], first["received_on"]),
                "qc_gap": self.qc_gap(suspect_raw),
            }
            inv["radius"] = {"anchor": "raw", **self.raw_totals(suspect_raw), **from_raw}
        elif plant_alarms:
            forward_lots = self.lots_from_alarms(plant_alarms)
            inv["radius"] = {"anchor": "plant", "alarm_sids": plant_alarms}
        if forward_lots:
            inv["radius"].update(self.forward(forward_lots))
            inv["siblings"] = self.complaints_on(inv["radius"]["shipment_sids"])
        return inv


class FixtureGraph:
    """Serves saved investigate() results when TuringDB is not reachable."""

    live = False

    def __init__(self, settings: Settings):
        self.settings = settings

    def complaints(self) -> list[dict]:
        index = FIXTURES / "complaints.json"
        rows = json.loads(index.read_text()) if index.exists() else []
        saved = {f.stem for f in FIXTURES.glob("CP-*.json")}
        return [r for r in rows if r["code"] in saved]

    def find_complaint(self, delivery: str = "", spoken: str = "") -> str | None:
        return match_complaint(self.complaints(), delivery, spoken)

    def investigate(self, code: str) -> dict:
        path = FIXTURES / f"{code}.json"
        if not path.exists():
            raise LookupError(f"TuringDB is down and there is no fixture {path.name}")
        data = json.loads(path.read_text())
        data["source"] = "fixture"
        return data


def connect(settings: Settings):
    """Live graph if possible, otherwise the fixtures. Never blocks the demo."""
    try:
        g = GraphClient(settings)
        g.q("MATCH (c:Complaint) RETURN count(c) AS n")
        return g
    except Exception as exc:  # noqa: BLE001
        print(f"[graph] TuringDB not reachable ({exc}); using fixtures")
        return FixtureGraph(settings)
