"""Run one case in the terminal, no web server.

    uv run scripts/run_case.py                 # the default complaint (RECOURSE_DEFAULT_COMPLAINT, else CP-2602)
    uv run scripts/run_case.py CP-2601 --auto  # any complaint in the graph, approved automatically
    uv run scripts/run_case.py --list          # every complaint, grouped by kind
"""
from __future__ import annotations

import argparse
import asyncio
from collections import defaultdict

from recourse.case_runner import CaseRunner
from recourse.config import get_settings
from recourse.graph import connect
from recourse.narrowing import classify


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("complaint", nargs="?")
    ap.add_argument("--auto", action="store_true", help="approve without asking")
    ap.add_argument("--list", action="store_true", help="list the complaints and exit")
    a = ap.parse_args()
    settings = get_settings()
    graph = connect(settings)
    if a.list:
        groups = defaultdict(list)
        for r in graph.complaints():
            groups[classify(r["text"])[1]].append(r)
        for label, rows in sorted(groups.items()):
            print(f"\n{label} ({len(rows)})")
            for r in rows:
                print(f"  {r['code']}  {r['customer']:<28} {r['text'][:60]}")
        return
    runner = CaseRunner(settings, graph)
    case = runner.start((a.complaint or settings.default_complaint).upper(), trigger="terminal")
    while not case.task.done():
        await asyncio.sleep(0.2)
        if case.decision is not None and not case.decision.done():
            if a.auto:
                runner.approve(case.id, "approve", "terminal --auto")
            else:
                ans = await asyncio.to_thread(input, "Approve? [y/N] ")
                runner.approve(case.id, "approve" if ans.strip().lower().startswith("y") else "reject", "terminal")
    await case.task
    claim = case.result.get("claim")
    if claim:
        print("\n" + claim["text"])


if __name__ == "__main__":
    asyncio.run(main())
