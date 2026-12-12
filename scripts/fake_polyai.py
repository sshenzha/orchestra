"""Play PolyAI's hosted agents against a running server, to rehearse without real calls.

    RECOURSE_PHONE_DRY_RUN=1 RECOURSE_PHONES="supplier:halvard=+447700900001,carrier:2=+447700900002" \\
        uvicorn recourse.app:app --port 8000
    python scripts/fake_polyai.py                     # phones in the complaint, then answers every call
    python scripts/fake_polyai.py --no-complaint      # only answer calls (start the case from the dashboard)

Answers come from scripted_answers in data/parties.yaml. Uses RECOURSE_WEBHOOK_KEY from .env if set.
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

import httpx
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from recourse.config import ROOT, get_settings  # noqa: E402
from recourse.channels.base import guess_confirms  # noqa: E402


async def answer_call(http: httpx.AsyncClient, call: dict, scripts: dict, delay: float) -> None:
    brief = (await http.get("/api/polyai/brief", params={"call_id": call["call_id"]})).raise_for_status().json()
    print(f"  {brief['party_name']}: picked up, {len(brief['questions'])} questions")
    answers = scripts.get(call["party"], {})
    for q in brief["questions"]:
        await asyncio.sleep(delay)
        text = answers.get(q["id"], "I will need to check and come back to you.")
        await http.post("/api/polyai/answer", json={"call_id": call["call_id"], "question_id": q["id"],
                                                    "answer": text, "confirms": guess_confirms(text)})
        print(f"  {brief['party_name']}: {q['id']} -> {text[:60]}")
    await http.post("/api/polyai/end", json={"call_id": call["call_id"], "summary": "Rehearsal call completed."})


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:8000")
    ap.add_argument("--no-complaint", action="store_true")
    ap.add_argument("--delay", type=float, default=2.0, help="seconds between answers")
    ap.add_argument("--wait", type=float, default=90, help="seconds to keep answering calls")
    a = ap.parse_args()
    key = get_settings().webhook_key
    scripts = {p["sid"]: p.get("scripted_answers", {}) for p in yaml.safe_load((ROOT / "data" / "parties.yaml").read_text())}
    async with httpx.AsyncClient(base_url=a.url, headers={"X-Recourse-Key": key} if key else {}, timeout=10) as http:
        if not a.no_complaint:
            r = (await http.post("/api/polyai/complaint", json={
                "customer": "Brennmoor PET", "delivery": "D L 809080",
                "problem": "Our MEG from delivery DL-809080 arrived with a yellowish colour"})).raise_for_status().json()
            print(f"Complaint phoned in: case {r['case_id']} for {r['complaint']}. Agent says: {r['say']}")
        seen: set[str] = set()
        tasks = []
        loop = asyncio.get_running_loop()
        stop = loop.time() + a.wait
        while loop.time() < stop:
            for call in (await http.get("/api/polyai/calls")).raise_for_status().json():
                if call["call_id"] not in seen:
                    seen.add(call["call_id"])
                    tasks.append(asyncio.create_task(answer_call(http, call, scripts, a.delay)))
            await asyncio.sleep(1)
            if tasks and all(t.done() for t in tasks) and not (await http.get("/api/polyai/calls")).json():
                break
        await asyncio.gather(*tasks)
    print(f"Done: answered {len(seen)} calls.")


if __name__ == "__main__":
    asyncio.run(main())
