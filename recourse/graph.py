"""TuringDB access: a fixed query library for the case runner, plus a fixture fallback.

Every question the demo asks is one function here, so the model never writes free
Cypher on stage. `investigate()` runs them all and returns one plain dict that the
rest of the code works from. If TuringDB is down, `FixtureGraph` serves the same
dict from data/fixtures/<complaint>.json (made with scripts/snapshot_fixture.py).

Notes for TuringDB 3.1 (checked against petrochem_ops):
- `round(x, 2)` is not supported; round in Python instead.
- `LIMIT $param` is not supported; slice the rows in Python.
- An unknown label or property returns 0 rows, not an error.
- Pass values as parameters ($code), never format them into the query.
"""
from __future__ import annotations

import json
from datetime import date, timedelta
from typing import Any

from .config import ROOT, Settings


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
            except Exception:  # pandas NA raises on comparison
                v = None
            if hasattr(v, "item"):
                v = v.item()
            clean[key] = v
        out.append(clean)
    return out


class GraphClient:
    def __init__(self, settings: Settings):
        from turingdb import TuringDB

        self.settings = settings
        self.db = TuringDB(host=settings.turingdb_host, port=settings.turingdb_port)
        self.db.set_graph(settings.graph)
        self.live = True

    def q(self, cypher: str, params: dict | None = None) -> list[dict[str, Any]]:
        df = self.db.query(cypher, params) if params else self.db.query(cypher)
        return _rows(df)

    def run_cypher(self, cypher: str, params: dict | None = None) -> list[dict[str, Any]]:
        """Read-only escape hatch for follow-up questions. Refuses anything that writes."""
        banned = ("CREATE", "MERGE", "SET ", "DELETE", "REMOVE", "CHANGE", "COMMIT", "LOAD")
        if any(b in cypher.upper() for b in banned):
            raise ValueError("run_cypher is read-only")
        return self.q(cypher, params)[:200]

    # ---------- query library: one function per question ----------

    def complaint(self, code: str) -> dict | None:
        rows = self.q(
            """MATCH (cp:Complaint {code: $code})-[:FROM_CUSTOMER]->(cu:Customer),
                     (cp)-[:ABOUT_SHIPMENT]->(sh:Shipment)-[:BY_CARRIER]->(ca:Carrier)
               OPTIONAL MATCH (cu)-[:MANAGED_BY]->(am:Employee)
               OPTIONAL MATCH (i:Invoice)-[:BILLS]->(sh)
               RETURN cp.sid AS sid, cp.code AS code, cp.text AS text, cp.received_on AS received_on,
                      cp.status AS status, cu.sid AS customer_sid, cu.name AS customer, cu.country AS country,
                      cu.size AS customer_size, sh.sid AS shipment_sid, sh.code AS shipment, sh.shipped_on AS shipped_on,
                      sh.late AS late, ca.sid AS carrier_sid, ca.name AS carrier, ca.mode AS carrier_mode,
                      am.name AS account_manager, i.amount AS invoice_eur""",
            {"code": code},
        )
        return rows[0] if rows else None

    def upstream(self, code: str) -> list[dict]:
        """Complaint -> shipment -> finished lot -> EO lot -> raw lot -> supplier site -> supplier, with incoming results."""
        return self.q(
            """MATCH (cp:Complaint {code: $code})-[:ABOUT_SHIPMENT]->(sh:Shipment)-[:CARRIES_LOT]->(l:Lot)
                     -[:CONSUMED]->(eo:IntermediateLot)-[:CONSUMED]->(r:RawMaterialLot)-[:SHIPPED_FROM]->(site:SupplierSite)
                     <-[:HAS_SITE]-(s:Supplier)
               OPTIONAL MATCH (r)-[:HAS_RESULT]->(lr:LabResult {kind: "incoming"})
               RETURN DISTINCT l.code AS lot, l.sid AS lot_sid, eo.code AS eo_lot, eo.selectivity AS eo_selectivity,
                      r.code AS raw_lot, r.sid AS raw_sid, r.quantity AS tonnes, r.received_on AS received_on,
                      lr.parameter AS parameter, lr.value AS value, lr.unit AS unit, lr.status AS result,
                      site.sid AS site_sid, site.name AS site, site.kind AS site_kind, site.incident AS incident,
                      s.sid AS supplier_sid, s.name AS supplier, s.country AS supplier_country
               ORDER BY raw_lot""",
            {"code": code},
        )

    def site_baseline(self, site_sid: str, around: str, days: int = 45) -> list[dict]:
        """Faulty vs good: incoming results for every lot from the same site in the same window."""
        d = date.fromisoformat(around)
        return self.q(
            """MATCH (r:RawMaterialLot)-[:SHIPPED_FROM]->(site:SupplierSite {sid: $site})
               WHERE r.received_on >= $start AND r.received_on <= $end
               MATCH (r)-[:HAS_RESULT]->(lr:LabResult {kind: "incoming"})
               RETURN lr.status AS result, count(DISTINCT r) AS lots, avg(lr.value) AS avg_value,
                      min(lr.value) AS min_value, max(lr.value) AS max_value""",
            {"site": site_sid, "start": str(d - timedelta(days=days)), "end": str(d + timedelta(days=days))},
        )

    def other_sites_baseline(self, substance_sid_of_raw: str, exclude_site: str, around: str, days: int = 45) -> list[dict]:
        """Same raw material from other suppliers in the same window. Clean results there point at one source."""
        d = date.fromisoformat(around)
        return self.q(
            """MATCH (r0:RawMaterialLot {sid: $raw})-[:OF_SUBSTANCE]->(sb:Substance)
               MATCH (r:RawMaterialLot)-[:OF_SUBSTANCE]->(sb), (r)-[:SHIPPED_FROM]->(site:SupplierSite)
               WHERE site.sid <> $exclude AND r.received_on >= $start AND r.received_on <= $end
               MATCH (r)-[:HAS_RESULT]->(lr:LabResult {kind: "incoming"})
               RETURN site.name AS site, count(DISTINCT r) AS lots, avg(lr.value) AS avg_value,
                      sum(CASE WHEN lr.status = "fail" THEN 1 ELSE 0 END) AS fails""",
            {"raw": substance_sid_of_raw, "exclude": exclude_site,
             "start": str(d - timedelta(days=days)), "end": str(d + timedelta(days=days))},
        )

    def sibling_complaints(self, raw_sids: list[str]) -> list[dict]:
        """Other complaints whose lots trace to the same raw lots, and who carried them."""
        return self.q(
            """MATCH (r:RawMaterialLot)<-[:CONSUMED*1..2]-(l:Lot)<-[:CARRIES_LOT]-(sh:Shipment)<-[:ABOUT_SHIPMENT]-(cp:Complaint)
               WHERE r.sid IN $raw
               MATCH (cp)-[:FROM_CUSTOMER]->(cu:Customer), (sh)-[:BY_CARRIER]->(ca:Carrier)
               OPTIONAL MATCH (i:Invoice)-[:BILLS]->(sh)
               RETURN DISTINCT cp.code AS code, cp.text AS text, cp.received_on AS received_on, cu.name AS customer,
                      ca.sid AS carrier_sid, ca.name AS carrier, sh.code AS shipment, i.amount AS invoice_eur
               ORDER BY received_on""",
            {"raw": raw_sids},
        )

    def plant_alarms_on_lots(self, lot_sids: list[str]) -> list[dict]:
        return self.q(
            """MATCH (a:AlarmEvent)-[:AFFECTED]->(l:Lot) WHERE l.sid IN $lots
               RETURN a.code AS alarm, a.name AS name, a.cause AS cause, l.code AS lot""",
            {"lots": lot_sids},
        )

    def incoming_qc_gap(self, raw_sids: list[str]) -> list[dict]:
        """Raw lots that failed incoming testing but were still consumed: a Norvane control gap."""
        return self.q(
            """MATCH (r:RawMaterialLot)-[:HAS_RESULT]->(lr:LabResult {kind: "incoming", status: "fail"})
               WHERE r.sid IN $raw
               MATCH (r)<-[:CONSUMED]-(eo:Lot)
               OPTIONAL MATCH (w:WorkItem)-[:ABOUT]->(r)
               WHERE w.name STARTS WITH "Receive and test"
               RETURN r.code AS raw_lot, lr.value AS value, count(DISTINCT eo) AS consumed_by,
                      collect(DISTINCT w.sla_breached) AS receive_sla_breached""",
            {"raw": raw_sids},
        )

    def recall_radius(self, raw_sids: list[str]) -> dict:
        totals = self.q(
            """MATCH (r:RawMaterialLot)<-[:CONSUMED*1..2]-(l:Lot)<-[:CARRIES_LOT]-(sh:Shipment)
               WHERE r.sid IN $raw AND NOT l:IntermediateLot
               OPTIONAL MATCH (i:Invoice)-[:BILLS]->(sh)
               RETURN count(DISTINCT l) AS finished_lots, count(DISTINCT sh) AS shipments, sum(DISTINCT i.amount) AS invoiced_eur""",
            {"raw": raw_sids},
        )[0]
        eo = self.q(
            """MATCH (r:RawMaterialLot)<-[:CONSUMED]-(eo:IntermediateLot) WHERE r.sid IN $raw
               RETURN count(DISTINCT eo) AS eo_lots""",
            {"raw": raw_sids},
        )[0]
        reach = self.q(
            """MATCH (r:RawMaterialLot)<-[:CONSUMED*1..2]-(l:Lot)<-[:CARRIES_LOT]-(sh:Shipment)-[:FULFILS]->(:OrderLine)
                     <-[:HAS_LINE]-(:SalesOrder)-[:PLACED_BY]->(c:Customer)-[:IN_COUNTRY]->(co:Country)
               WHERE r.sid IN $raw AND NOT l:IntermediateLot
               RETURN count(DISTINCT c) AS customers, count(DISTINCT co) AS countries""",
            {"raw": raw_sids},
        )[0]
        raw = self.q(
            "MATCH (r:RawMaterialLot) WHERE r.sid IN $raw RETURN count(r) AS raw_lots, sum(r.quantity) AS raw_tonnes, "
            "min(r.received_on) AS first_received, max(r.received_on) AS last_received",
            {"raw": raw_sids},
        )[0]
        return {**raw, **eo, **totals, **reach}

    def radius_carriers(self, raw_sids: list[str]) -> list[dict]:
        return self.q(
            """MATCH (r:RawMaterialLot)<-[:CONSUMED*1..2]-(l:Lot)<-[:CARRIES_LOT]-(sh:Shipment)-[:BY_CARRIER]->(ca:Carrier)
               WHERE r.sid IN $raw AND NOT l:IntermediateLot
               RETURN ca.sid AS sid, ca.name AS name, ca.mode AS mode, count(DISTINCT sh) AS shipments,
                      max(sh.shipped_on) AS last_shipped
               ORDER BY shipments DESC""",
            {"raw": raw_sids},
        )

    def radius_customers(self, raw_sids: list[str], limit: int = 5) -> list[dict]:
        return self.q(
            """MATCH (r:RawMaterialLot)<-[:CONSUMED*1..2]-(l:Lot)<-[:CARRIES_LOT]-(sh:Shipment)-[:FULFILS]->(:OrderLine)
                     <-[:HAS_LINE]-(:SalesOrder)-[:PLACED_BY]->(c:Customer)
               WHERE r.sid IN $raw AND NOT l:IntermediateLot
               OPTIONAL MATCH (i:Invoice)-[:BILLS]->(sh)
               RETURN c.sid AS sid, c.name AS name, c.country AS country, c.size AS size,
                      count(DISTINCT l) AS lots, count(DISTINCT sh) AS shipments, sum(DISTINCT i.amount) AS invoiced_eur
               ORDER BY lots DESC, shipments DESC""",
            {"raw": raw_sids},
        )[:limit]

    def purchase_price(self, raw_sids: list[str]) -> list[dict]:
        return self.q(
            """MATCH (r:RawMaterialLot)-[:DELIVERED_UNDER]->(po:PurchaseOrder) WHERE r.sid IN $raw
               RETURN DISTINCT po.code AS po, po.unit_price AS unit_price_eur_t""",
            {"raw": raw_sids},
        )

    def supervisor(self, role_code: str = "mgr_quality") -> dict | None:
        rows = self.q(
            "MATCH (r:Role {code: $role})<-[:HAS_ROLE]-(e:Employee) RETURN e.sid AS sid, e.name AS name, e.email AS email LIMIT 1",
            {"role": role_code},
        )
        return rows[0] if rows else None

    def find_complaint(self, delivery: str = "", spoken: str = "") -> str | None:
        """Complaint for a delivery code, else the newest one whose customer name the caller said.
        Matched in Python because TuringDB 3.1 string functions are not reliable."""
        rows = self.q("""MATCH (cp:Complaint)-[:FROM_CUSTOMER]->(cu:Customer), (cp)-[:ABOUT_SHIPMENT]->(sh:Shipment)
                         RETURN cp.code AS code, cu.name AS customer, sh.code AS shipment, cp.received_on AS received_on""")
        return _match_complaint(rows, delivery, spoken)

    # ---------- one call that gathers everything the case needs ----------

    def investigate(self, code: str) -> dict:
        cp = self.complaint(code)
        if not cp:
            raise LookupError(f"No complaint {code} in graph {self.settings.graph}")
        path = self.upstream(code)
        failed = [r for r in path if r.get("result") == "fail"]
        suspect_raw = sorted({r["raw_sid"] for r in failed})
        site_sid = failed[0]["site_sid"] if failed else (path[0]["site_sid"] if path else None)
        around = failed[0]["received_on"] if failed else cp["received_on"]
        # widen to every failed lot from the same site in the window: that is the recall radius
        if site_sid:
            same_site_failed = self.q(
                """MATCH (r:RawMaterialLot)-[:SHIPPED_FROM]->(:SupplierSite {sid: $site}),
                         (r)-[:HAS_RESULT]->(:LabResult {kind: "incoming", status: "fail"})
                   WHERE r.received_on >= $start AND r.received_on <= $end
                   RETURN DISTINCT r.sid AS sid""",
                {"site": site_sid, "start": str(date.fromisoformat(around) - timedelta(days=45)),
                 "end": str(date.fromisoformat(around) + timedelta(days=45))},
            )
            suspect_raw = sorted({*suspect_raw, *[r["sid"] for r in same_site_failed]})
        lot_sids = sorted({r["lot_sid"] for r in path})
        return {
            "complaint": cp,
            "path": path,
            "suspect_raw_sids": suspect_raw,
            "site_baseline": self.site_baseline(site_sid, around) if site_sid else [],
            "other_sites": self.other_sites_baseline(path[0]["raw_sid"], site_sid, around) if path else [],
            "siblings": self.sibling_complaints(suspect_raw) if suspect_raw else [],
            "plant_alarms": self.plant_alarms_on_lots(lot_sids) if lot_sids else [],
            "incoming_qc_gap": self.incoming_qc_gap(suspect_raw) if suspect_raw else [],
            "radius": self.recall_radius(suspect_raw) if suspect_raw else {},
            "radius_carriers": self.radius_carriers(suspect_raw) if suspect_raw else [],
            "radius_customers": self.radius_customers(suspect_raw) if suspect_raw else [],
            "purchase": self.purchase_price(suspect_raw) if suspect_raw else [],
            "supervisor": self.supervisor(),
            "source": "turingdb",
        }


def _match_complaint(rows: list[dict], delivery: str, spoken: str) -> str | None:
    if delivery:
        hit = [r for r in rows if (r.get("shipment") or "").upper() == delivery.upper()]
        if hit:
            return hit[0]["code"]
    low = (spoken or "").lower()
    hit = [r for r in rows if r.get("customer") and r["customer"].lower() in low]
    if not hit:  # "Brennmoor" alone should still find "Brennmoor PET"
        hit = [r for r in rows if r.get("customer") and r["customer"].lower().split()[0] in low.split()]
    hit.sort(key=lambda r: str(r.get("received_on") or ""), reverse=True)
    return hit[0]["code"] if hit else None


class FixtureGraph:
    """Serves a saved investigate() result when TuringDB is not reachable."""

    live = False

    def __init__(self, settings: Settings):
        self.settings = settings
        self.dir = ROOT / "data" / "fixtures"

    def find_complaint(self, delivery: str = "", spoken: str = "") -> str | None:
        rows = []
        for f in self.dir.glob("*.json"):
            cp = json.loads(f.read_text()).get("complaint", {})
            rows.append({"code": cp.get("code"), "customer": cp.get("customer"), "shipment": cp.get("shipment"),
                         "received_on": cp.get("received_on")})
        return _match_complaint(rows, delivery, spoken)

    def investigate(self, code: str) -> dict:
        path = self.dir / f"{code}.json"
        if not path.exists():
            raise LookupError(f"TuringDB is down and there is no fixture {path.name}")
        data = json.loads(path.read_text())
        data["source"] = "fixture"
        return data

    def run_cypher(self, cypher: str, params: dict | None = None):
        raise RuntimeError("TuringDB is not reachable; follow-up queries need the live graph")


def connect(settings: Settings):
    """Live graph if possible, otherwise the fixture. Never blocks the demo."""
    try:
        g = GraphClient(settings)
        g.q("MATCH (c:Complaint) RETURN count(c) AS n")
        return g
    except Exception as exc:  # noqa: BLE001
        print(f"[graph] TuringDB not reachable ({exc}); using fixtures")
        return FixtureGraph(settings)
