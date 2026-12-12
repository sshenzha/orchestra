"""Pick a workflow for a request and plan its steps. Keyword and word overlap only: deterministic, no model.

Workflow score = 0.25 per trigger keyword found + 0.05 per description word shared (at most 3), capped at 1.
"""
from __future__ import annotations

import re
from typing import Any

import yaml

from .actions import ACTIONS
from .store import SEED_DIR, normalise_definition

STOP = {"with", "from", "that", "this", "when", "into", "they", "them", "were", "have", "than", "then", "their", "about",
        "after", "every", "each", "against", "which", "what", "there", "where", "only"}


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9][a-z0-9-]*", (text or "").lower()) if len(w) > 3 and w not in STOP}


def _matches(keyword: str, text: str) -> bool:
    kw = keyword.lower().strip()
    if not kw:
        return False
    if " " in kw or "-" in kw:
        return kw in text
    return re.search(rf"\b{re.escape(kw)}", text) is not None  # prefix match: "contamin" finds "contaminated"


def _seed_workflows() -> list[dict[str, Any]]:
    return [normalise_definition(yaml.safe_load(f.read_text())) for f in sorted(SEED_DIR.glob("*.yaml"))]


def rank_workflows(request_text: str, business: str | None = None,
                   workflows: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """Every workflow (for the business, if given) with a score 0..1 and a one-line reason, best first."""
    text = (request_text or "").lower()
    words = _words(text)
    ranked = []
    for wf in workflows if workflows is not None else _seed_workflows():
        d = wf.get("definition") or wf
        if business and (d.get("business") or "").lower() != business.lower():
            continue
        hits = [k for k in d.get("trigger_keywords") or [] if _matches(k, text)]
        shared = sorted(words & _words(f"{d.get('name', '')} {d.get('description', '')}"))[:3]
        score = round(min(1.0, 0.25 * len(hits) + 0.05 * len(shared)), 2)
        parts = []
        if hits:
            parts.append(f"matched keywords: {', '.join(hits)}")
        if shared:
            parts.append(f"shares words with the description: {', '.join(shared)}")
        ranked.append({"workflow_id": d["id"], "name": d.get("name"), "business": d.get("business"), "score": score,
                       "reason": ("; ".join(parts) if parts else "no keyword matched").capitalize() + "."})
    ranked.sort(key=lambda r: (-r["score"], r["workflow_id"]))
    return ranked


def plan(workflow: dict[str, Any], request_text: str = "") -> list[dict[str, Any]]:
    """Per step: include or skip, why, and how sure the planner is that the step will run as planned."""
    d = workflow.get("definition") or workflow
    steps = []
    for s in d["steps"]:
        if s["action"] not in ACTIONS:
            steps.append({"step_id": s["id"], "name": s["name"], "include": False, "confidence": 1.0,
                          "reason": f"Unknown action '{s['action']}', so this step cannot run."})
            continue
        if s.get("skip_if"):
            reason, conf = f"Runs unless {s['skip_if']}; checked when the step is reached.", 0.7
        elif s.get("requires_human"):
            reason, conf = f"Runs, then waits for approval by {s.get('assignee_role') or 'a person'}.", 1.0
        else:
            reason, conf = (f"Runs after {', '.join(s['depends_on'])}." if s["depends_on"] else "Runs first."), 1.0
        if not s.get("requires_human"):
            reason += f" A person reviews it if confidence falls below {s['confidence_threshold']:.2f}."
        steps.append({"step_id": s["id"], "name": s["name"], "include": True, "confidence": conf, "reason": reason})
    return steps
