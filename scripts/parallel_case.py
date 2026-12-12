"""Ring the supplier and the haulier at the same time, then print the agent's decision from their answers.

    .venv/bin/python scripts/parallel_case.py https://<tunnel-host>

Numbers come from .env: SUPPLIER_PHONE and HAULIER_PHONE (both must be verified on a Twilio trial).
Needs the bridge running locally (scripts/twilio_bridge.py on port 8010). Each call is capped by TWILIO_TIME_LIMIT_S.
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from recourse.config import load_dotenv  # noqa: E402

load_dotenv()
BRIDGE = "http://127.0.0.1:8010"
FINAL = {"completed", "busy", "failed", "no-answer", "canceled"}


def mask(n: str) -> str:
    d = "".join(c for c in n if c.isdigit())
    return f"+{d[:2]} ••• ••{d[-3:]}"


def main() -> None:
    if len(sys.argv) != 2 or not sys.argv[1].startswith("https://"):
        sys.exit("usage: parallel_case.py https://<tunnel-host>")
    base = sys.argv[1].rstrip("/")
    sid, token, from_ = (os.environ.get(k, "") for k in ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_FROM_NUMBER"))
    parties = {"supplier": os.environ.get("SUPPLIER_PHONE", ""), "haulier": os.environ.get("HAULIER_PHONE", "")}
    missing = [k for k, v in {"TWILIO_ACCOUNT_SID": sid, "TWILIO_AUTH_TOKEN": token, "TWILIO_FROM_NUMBER": from_,
                              "SUPPLIER_PHONE": parties["supplier"], "HAULIER_PHONE": parties["haulier"]}.items() if not v]
    if missing:
        sys.exit(f"missing in .env: {', '.join(missing)}")
    limit = os.environ.get("TWILIO_TIME_LIMIT_S", "90")
    api = f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Calls"
    httpx.post(f"{BRIDGE}/reset", timeout=5)
    calls = {}
    with httpx.Client(auth=(sid, token), timeout=15) as http:
        for role, number in parties.items():  # both requests go out back to back, so the phones ring together
            r = http.post(f"{api}.json", data={"To": number, "From": from_, "Url": f"{base}/twilio/voice?role={role}",
                                               "Method": "POST", "TimeLimit": limit})
            if r.status_code >= 400:
                print(f"{role} {mask(number)}: Twilio refused ({r.status_code}): {r.json().get('message')}")
                continue
            calls[role] = r.json()["sid"]
            print(f"{role:8} {mask(number)}: ringing (limit {limit} s)")
        status: dict[str, str] = {}
        deadline = time.time() + int(limit) + 60
        while calls and time.time() < deadline:
            for role, csid in calls.items():
                s = http.get(f"{api}/{csid}.json").json()
                if s.get("status") != status.get(role):
                    status[role] = s.get("status")
                    dur = f" ({s.get('duration')} s)" if s.get("duration") else ""
                    print(f"{role:8} {s.get('status')}{dur}")
            if all(status.get(r) in FINAL for r in calls):
                break
            time.sleep(2)
    time.sleep(2)
    res = httpx.get(f"{BRIDGE}/results", timeout=5).json()
    d = res["decision"]
    print("\n=== What each party said ===")
    for role in ("supplier", "haulier"):
        for qid, a in res["results"].get(role, {}).get("answers", {}).items():
            print(f"{role:8} {qid:12} {'YES' if a['confirms'] else 'NO ':3}  {a['answer']}")
    print("\n=== Identity checks ===")
    for i in d.get("identity", []):
        print(i)
    print("\n=== Agent decision ===")
    print(f"Finding:  {d['finding']}")
    for e in d["evidence"]:
        print(f"Evidence: {e}")
    for a in d["actions"]:
        print(f"Next:     {a}")
    print(f"Approval: {d['approval']}")


if __name__ == "__main__":
    main()
