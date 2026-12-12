"""Run one case in the terminal, no web server.

    python scripts/run_case.py CP-2602              # asks you to approve in the terminal
    python scripts/run_case.py CP-2602 --auto       # approves automatically
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from recourse.case_runner import CaseRunner  # noqa: E402
from recourse.config import get_settings  # noqa: E402
from recourse.graph import connect  # noqa: E402


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("complaint", nargs="?", default="CP-2602")
    ap.add_argument("--auto", action="store_true", help="approve without asking")
    a = ap.parse_args()
    settings = get_settings()
    runner = CaseRunner(settings, connect(settings))
    case = runner.start(a.complaint, trigger="terminal")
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
