"""Check that the PolyAI key in .env works: one text round trip with Dialog-RSN-1.

    python scripts/check_polyai.py
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from recourse.channels.polyai_realtime import check_key  # noqa: E402
from recourse.config import get_settings  # noqa: E402

REGIONAL = ["wss://api.studio.poly.ai/v1/realtime", "wss://api.uk.poly.ai/v1/realtime",
            "wss://api.us.poly.ai/v1/realtime", "wss://api.eu.poly.ai/v1/realtime"]


async def main() -> None:
    s = get_settings()
    if not s.poly_api_key:
        sys.exit("No PolyAI key. Put POLY_API_KEY=... in .env")
    print(f"Key found ({len(s.poly_api_key)} characters).")
    for url in [s.poly_realtime_url] + [u for u in REGIONAL if u != s.poly_realtime_url]:
        try:
            reply = await asyncio.wait_for(check_key(url, s.poly_api_key), 30)
            print(f"OK  {url}\n    Dialog-RSN-1 said: {reply!r}")
            if url != s.poly_realtime_url:
                print(f"    Put POLY_REALTIME_URL={url} in .env")
            return
        except Exception as exc:  # noqa: BLE001
            print(f"NO  {url}: {type(exc).__name__}: {exc}")
    sys.exit("The key did not work on any host. Check it in Dialog Studio, or ask the PolyAI team.")


if __name__ == "__main__":
    asyncio.run(main())
