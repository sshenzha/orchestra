"""Ring TEST_PHONE through Twilio; the call is bridged to PolyAI by scripts/twilio_bridge.py.

    .venv/bin/python scripts/twilio_call.py https://<public-host-of-the-bridge>

TEST_PHONE can hold several numbers separated by commas: they are rung at the same time.
Needs TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN and TWILIO_FROM_NUMBER in .env. Numbers are never printed in full.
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


def mask(n: str) -> str:
    d = "".join(c for c in n if c.isdigit())
    return f"+{d[:2]} ••• ••{d[-3:]}"


def main() -> None:
    if len(sys.argv) != 2 or not sys.argv[1].startswith("https://"):
        sys.exit("usage: twilio_call.py https://<bridge-host>")
    base = sys.argv[1].rstrip("/")
    sid, token, from_ = (os.environ.get(k, "") for k in ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_FROM_NUMBER"))
    numbers = [n.strip().replace(" ", "") for n in os.environ.get("TEST_PHONE", "").split(",") if n.strip()]
    missing = [k for k, v in (("TWILIO_ACCOUNT_SID", sid), ("TWILIO_AUTH_TOKEN", token),
                              ("TWILIO_FROM_NUMBER", from_), ("TEST_PHONE", numbers)) if not v]
    if missing:
        sys.exit(f"missing in .env: {', '.join(missing)}")
    limit = os.environ.get("TWILIO_TIME_LIMIT_S", "90")
    api = f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Calls"
    calls = []
    with httpx.Client(auth=(sid, token), timeout=15) as http:
        for n in numbers:
            r = http.post(f"{api}.json", data={"To": n, "From": from_, "Url": f"{base}/twilio/voice",
                                               "Method": "POST", "TimeLimit": limit})
            if r.status_code >= 400:
                print(f"{mask(n)}: Twilio refused ({r.status_code}): {r.json().get('message')}")
                continue
            calls.append((n, r.json()["sid"]))
            print(f"{mask(n)}: ringing (limit {limit} s)")
        deadline = time.time() + int(limit) + 60
        final = {"completed", "busy", "failed", "no-answer", "canceled"}
        status = {}
        while calls and time.time() < deadline:
            for n, csid in calls:
                s = http.get(f"{api}/{csid}.json").json()
                if s.get("status") != status.get(csid):
                    status[csid] = s.get("status")
                    print(f"{mask(n)}: {s.get('status')} {('(' + str(s.get('duration')) + ' s)') if s.get('duration') else ''}")
            if all(status.get(c) in final for _, c in calls):
                break
            time.sleep(3)


if __name__ == "__main__":
    main()
