"""Explainable, deterministic step confidence from graded evidence.

Rule, in order:
1. Each evidence item has a grade with a fixed weight (GRADE_WEIGHTS).
2. Confidence is the plain average of the weights (a missing item counts as 0 and pulls it down).
3. It is capped by the weakest item marked `required`.
4. If no item is stronger than verbal, it is capped at VERBAL_CAP (0.6): what someone said is never enough alone.
5. If the action reports its own confidence (for example the fault score of the lead party), the lower one wins.
"""
from __future__ import annotations

from collections import Counter
from typing import Any

GRADE_WEIGHTS = {"system_record": 0.9, "signed_document": 0.8, "verbal": 0.5, "missing": 0.0}
VERBAL_CAP = 0.6


def step_confidence(evidence: list[dict[str, Any]], action_confidence: float | None = None) -> float:
    if not evidence:
        return round(min(action_confidence, 0.0) if action_confidence is not None else 0.0, 2)
    weights = [GRADE_WEIGHTS.get(e.get("grade", "missing"), 0.0) for e in evidence]
    conf = sum(weights) / len(weights)
    required = [GRADE_WEIGHTS.get(e.get("grade", "missing"), 0.0) for e in evidence if e.get("required")]
    if required:
        conf = min(conf, min(required))
    if all(e.get("grade") in ("verbal", "missing") for e in evidence):
        conf = min(conf, VERBAL_CAP)
    if action_confidence is not None:
        conf = min(conf, action_confidence)
    return round(conf, 2)


def evidence_summary(evidence: list[dict[str, Any]]) -> str:
    """'3 system records, 2 verbal, 1 missing' for task reasons."""
    if not evidence:
        return "no evidence"
    names = {"system_record": "system record", "signed_document": "signed document", "verbal": "verbal", "missing": "missing"}
    counts = Counter(e.get("grade", "missing") for e in evidence)
    parts = []
    for grade in GRADE_WEIGHTS:
        n = counts.get(grade, 0)
        if n:
            label = names[grade] + ("s" if n > 1 and grade in ("system_record", "signed_document") else "")
            parts.append(f"{n} {label}")
    return ", ".join(parts)
