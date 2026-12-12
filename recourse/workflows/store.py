"""SQLite storage for workflows, runs, step results and tasks. One small file: data/recourse.db.

Workflows in data/workflows/*.yaml that are not stored yet are added on startup.
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import uuid
from pathlib import Path
from typing import Any

import yaml

from ..config import ROOT
from ..models import now_iso

DB_PATH = Path(os.environ.get("RECOURSE_DB", ROOT / "data" / "recourse.db"))
SEED_DIR = ROOT / "data" / "workflows"
DEFAULT_THRESHOLD = 0.8

SCHEMA = """
CREATE TABLE IF NOT EXISTS workflows (
  id TEXT PRIMARY KEY, business TEXT, name TEXT, description TEXT, trigger_keywords TEXT,
  definition TEXT, version INTEGER DEFAULT 1, created_at TEXT);
CREATE TABLE IF NOT EXISTS runs (
  id TEXT PRIMARY KEY, workflow_id TEXT, request_text TEXT, status TEXT, created_at TEXT, finished_at TEXT);
CREATE TABLE IF NOT EXISTS step_results (
  run_id TEXT, step_id TEXT, status TEXT, score REAL, confidence REAL, rank TEXT, rationale TEXT,
  evidence TEXT, output TEXT, started_at TEXT, ended_at TEXT, PRIMARY KEY (run_id, step_id));
CREATE TABLE IF NOT EXISTS tasks (
  id TEXT PRIMARY KEY, run_id TEXT, step_id TEXT, title TEXT, reason TEXT, confidence REAL, threshold REAL,
  options TEXT, assignee_role TEXT, status TEXT, resolution TEXT, resolved_by TEXT, created_at TEXT, resolved_at TEXT);
"""
JSON_COLS = {"trigger_keywords", "definition", "rank", "evidence", "output", "options", "resolution"}


def normalise_definition(d: dict[str, Any]) -> dict[str, Any]:
    """Fill defaults and check the step graph. Raises ValueError on a bad definition."""
    if not d.get("id") or not d.get("steps"):
        raise ValueError("a workflow needs an id and at least one step")
    ids = set()
    steps = []
    for s in d["steps"]:
        if not s.get("id") or not s.get("action"):
            raise ValueError(f"every step needs an id and an action: {s}")
        if s["id"] in ids:
            raise ValueError(f"duplicate step id {s['id']}")
        ids.add(s["id"])
        steps.append({"id": s["id"], "name": s.get("name") or s["id"], "action": s["action"],
                      "inputs": s.get("inputs") or {}, "depends_on": list(s.get("depends_on") or []),
                      "confidence_threshold": float(s.get("confidence_threshold", DEFAULT_THRESHOLD)),
                      "requires_human": bool(s.get("requires_human", False)),
                      "assignee_role": s.get("assignee_role") or "", "skip_if": s.get("skip_if") or ""})
    for s in steps:
        unknown = [x for x in s["depends_on"] if x not in ids]
        if unknown:
            raise ValueError(f"step {s['id']} depends on unknown steps {unknown}")
    return {"id": d["id"], "business": d.get("business", ""), "name": d.get("name") or d["id"],
            "description": d.get("description", ""), "trigger_keywords": list(d.get("trigger_keywords") or []),
            "steps": steps}


class Store:
    def __init__(self, path: Path | str = DB_PATH):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()
        self.db = sqlite3.connect(str(self.path), check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self.db.commit()

    # ---------- helpers ----------
    def _q(self, sql: str, args: tuple = ()) -> list[dict[str, Any]]:
        with self.lock:
            rows = self.db.execute(sql, args).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            for k in JSON_COLS & d.keys():
                d[k] = json.loads(d[k]) if d[k] else None
            out.append(d)
        return out

    def _x(self, sql: str, args: tuple = ()) -> None:
        with self.lock:
            self.db.execute(sql, args)
            self.db.commit()

    # ---------- workflows ----------
    def seed(self, folder: Path = SEED_DIR) -> int:
        """Add every YAML workflow that is not stored yet. Stored ones are never overwritten (edits via the API win)."""
        n = 0
        for f in sorted(folder.glob("*.yaml")):
            d = yaml.safe_load(f.read_text())
            if not self.get_workflow(d.get("id", "")):
                self.save_workflow(d)
                n += 1
        return n

    def save_workflow(self, definition: dict[str, Any]) -> dict[str, Any]:
        d = normalise_definition(definition)
        old = self.get_workflow(d["id"])
        version = (old["version"] + 1) if old else 1
        self._x("INSERT OR REPLACE INTO workflows VALUES (?,?,?,?,?,?,?,?)",
                (d["id"], d["business"], d["name"], d["description"], json.dumps(d["trigger_keywords"]),
                 json.dumps(d), version, old["created_at"] if old else now_iso()))
        return self.get_workflow(d["id"])

    def get_workflow(self, wid: str) -> dict[str, Any] | None:
        rows = self._q("SELECT * FROM workflows WHERE id=?", (wid,))
        return rows[0] if rows else None

    def list_workflows(self) -> list[dict[str, Any]]:
        return self._q("SELECT * FROM workflows ORDER BY business, id")

    # ---------- runs ----------
    def create_run(self, workflow_id: str, request_text: str) -> str:
        rid = uuid.uuid4().hex[:8]
        self._x("INSERT INTO runs VALUES (?,?,?,?,?,?)", (rid, workflow_id, request_text, "running", now_iso(), None))
        return rid

    def set_run_status(self, rid: str, status: str) -> None:
        finished = now_iso() if status in ("completed", "failed", "rejected") else None
        self._x("UPDATE runs SET status=?, finished_at=? WHERE id=?", (status, finished, rid))

    def get_run(self, rid: str) -> dict[str, Any] | None:
        rows = self._q("SELECT * FROM runs WHERE id=?", (rid,))
        if not rows:
            return None
        run = rows[0]
        run["steps"] = self.step_results(rid)
        run["tasks"] = self.list_tasks(run_id=rid)
        return run

    def list_runs(self, limit: int = 50) -> list[dict[str, Any]]:
        return self._q("SELECT * FROM runs ORDER BY created_at DESC LIMIT ?", (limit,))

    # ---------- step results ----------
    def save_step(self, rid: str, step_id: str, **f: Any) -> None:
        cur = self._q("SELECT * FROM step_results WHERE run_id=? AND step_id=?", (rid, step_id))
        row = cur[0] if cur else {"run_id": rid, "step_id": step_id, "status": "pending", "score": None, "confidence": None,
                                  "rank": None, "rationale": "", "evidence": None, "output": None,
                                  "started_at": None, "ended_at": None}
        row.update(f)
        vals = (row["status"], row["score"], row["confidence"], json.dumps(row["rank"]), row["rationale"],
                json.dumps(row["evidence"]), json.dumps(row["output"], default=str), row["started_at"], row["ended_at"])
        if cur:  # UPDATE keeps the rowid, so steps stay in the order they were defined
            self._x("UPDATE step_results SET status=?, score=?, confidence=?, rank=?, rationale=?, evidence=?, output=?, "
                    "started_at=?, ended_at=? WHERE run_id=? AND step_id=?", (*vals, rid, step_id))
        else:
            self._x("INSERT INTO step_results VALUES (?,?,?,?,?,?,?,?,?,?,?)", (rid, step_id, *vals))

    def step_results(self, rid: str) -> list[dict[str, Any]]:
        return self._q("SELECT * FROM step_results WHERE run_id=? ORDER BY rowid", (rid,))

    # ---------- tasks ----------
    def create_task(self, run_id: str, step_id: str, title: str, reason: str, confidence: float, threshold: float,
                    assignee_role: str, options: list[str] | None = None) -> dict[str, Any]:
        tid = uuid.uuid4().hex[:8]
        self._x("INSERT INTO tasks VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (tid, run_id, step_id, title, reason, confidence, threshold,
                 json.dumps(options or ["approve", "reject", "edit"]), assignee_role, "open", None, None, now_iso(), None))
        return self.get_task(tid)

    def resolve_task(self, tid: str, status: str, resolution: dict[str, Any], by: str) -> dict[str, Any]:
        self._x("UPDATE tasks SET status=?, resolution=?, resolved_by=?, resolved_at=? WHERE id=?",
                (status, json.dumps(resolution), by, now_iso(), tid))
        return self.get_task(tid)

    def get_task(self, tid: str) -> dict[str, Any] | None:
        rows = self._q("SELECT * FROM tasks WHERE id=?", (tid,))
        return rows[0] if rows else None

    def list_tasks(self, status: str | None = None, run_id: str | None = None) -> list[dict[str, Any]]:
        sql, args = "SELECT * FROM tasks WHERE 1=1", []
        if status:
            sql += " AND status=?"
            args.append(status)
        if run_id:
            sql += " AND run_id=?"
            args.append(run_id)
        return self._q(sql + " ORDER BY created_at DESC, rowid DESC", tuple(args))
