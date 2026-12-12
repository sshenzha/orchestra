"""Write the case back to TuringDB, following orchestra-datasets/docs/building-agents.md:
one change per run, each node created with its edges in one MATCH ... CREATE, one CHANGE SUBMIT."""
from __future__ import annotations

from .models import now_iso

AGENT_CODE = "recourse"


def _ensure_agent(db) -> None:
    if not db.query('MATCH (g:Agent {code: $c}) RETURN count(g) AS n', {"c": AGENT_CODE}).iloc[0, 0]:
        db.new_change()
        db.query('MATCH (s:ProcessStep {code: "cc_trace"})-[:PERFORMED_BY]->(r:Role {code: "qa_officer"}), '
                 '(sup:Role {code: "mgr_quality"}) '
                 'CREATE (g:Agent {sid: "agent:recourse", code: "recourse", name: "Recourse", '
                 'purpose: "Traces a failure to the party at fault, contacts the parties and drafts the recovery claim", '
                 'autonomy: "propose"})-[:CAN_PERFORM]->(s), (g)-[:SUPERVISED_BY]->(sup)')
        db.query("CHANGE SUBMIT")
        db.checkout("main")


def write_case(graph, case_id: str, complaint_code: str, actions: list[dict], approver_sid: str | None,
               approval_text: str) -> list[str]:
    """actions: dicts with kind, summary, outcome, confidence and an optional cite_label/cite_sid."""
    if not getattr(graph, "live", False):
        return []
    db = graph.db
    _ensure_agent(db)
    written = []
    at = now_iso()[:19]
    db.new_change()
    try:
        for i, a in enumerate(actions, 1):
            sid = f"act:recourse:{case_id}:{i}"
            params = {"code": AGENT_CODE, "cp": complaint_code, "sid": sid, "name": a["summary"][:120],
                      "kind": a["kind"], "summary": a["summary"], "outcome": a["outcome"], "at": at,
                      "conf": float(a.get("confidence", 0.0))}
            cite = ""
            if a.get("cite_sid") and a.get("cite_label"):
                cite = f", (k:{a['cite_label']} {{sid: $cite}})"
                params["cite"] = a["cite_sid"]
            db.query(f"""MATCH (g:Agent {{code: $code}}), (cp:Complaint {{code: $cp}}), (s:ProcessStep {{code: "cc_trace"}}){cite}
                         CREATE (x:AgentAction {{sid: $sid, name: $name, kind: $kind, summary: $summary, outcome: $outcome,
                                 at: $at, confidence: $conf, review_status: "pending_review"}})-[:TAKEN_BY]->(g),
                                (x)-[:FOR_STEP]->(s), (x)-[:ON]->(cp){', (x)-[:CITES]->(k)' if cite else ''}""", params)
            written.append(sid)
        if approver_sid:
            wid = f"wi:recourse:{case_id}"
            db.query("""MATCH (s:ProcessStep {code: "cc_capa"}), (cp:Complaint {code: $cp}), (e:Employee {sid: $emp})
                        CREATE (w:WorkItem {sid: $sid, name: $name, code: $code, status: "open", opened_at: $at})
                               -[:INSTANCE_OF]->(s), (w)-[:ABOUT]->(cp), (w)-[:ASSIGNED_TO]->(e)""",
                     {"cp": complaint_code, "emp": approver_sid, "sid": wid, "name": approval_text[:120],
                      "code": f"WI-RC-{case_id}", "at": at})
            written.append(wid)
        db.query("CHANGE SUBMIT")
    finally:
        db.checkout("main")
    return written


def record_review(graph, case_id: str, decision: str, by: str) -> None:
    """Second small change: the human decision on every action of this case."""
    if not getattr(graph, "live", False):
        return
    db = graph.db
    status = "approved" if decision == "approve" else "rejected"
    db.new_change()
    try:
        db.query("MATCH (x:AgentAction) WHERE x.sid STARTS WITH $p SET x.review_status = $s",
                 {"p": f"act:recourse:{case_id}:", "s": status})
        db.query("MATCH (w:WorkItem {sid: $w}) SET w.status = \"done\", w.closed_at = $at",
                 {"w": f"wi:recourse:{case_id}", "at": now_iso()[:19]})
        db.query("CHANGE SUBMIT")
    finally:
        db.checkout("main")
