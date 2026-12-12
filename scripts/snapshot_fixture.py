"""Save graph investigations to data/fixtures so the demo runs if TuringDB is down.

    uv run scripts/snapshot_fixture.py              # the demo set: every kind of complaint
    uv run scripts/snapshot_fixture.py CP-2602 ...  # particular complaints

Always rewrites data/fixtures/complaints.json, the index the offline picker reads.
"""
from __future__ import annotations

import json
import sys

from recourse.config import get_settings
from recourse.graph import FIXTURES, GraphClient

graph = GraphClient(get_settings())
complaints = graph.complaints()
codes = sys.argv[1:]
if not codes:
    # All quality and plant-delay complaints (the planted stories), plus the newest of every other kind.
    seen: set[str] = set()
    for r in sorted(complaints, key=lambda r: r["received_on"], reverse=True):
        if r["text"] not in seen:
            seen.add(r["text"])
            codes.append(r["code"])
    codes += [f"CP-{n}" for n in range(2601, 2610)] + [f"CP-{n}" for n in range(2770, 2776)]
FIXTURES.mkdir(parents=True, exist_ok=True)
(FIXTURES / "complaints.json").write_text(json.dumps(complaints, indent=1))
for code in sorted(set(codes)):
    data = graph.investigate(code)
    data.get("radius", {}).pop("shipment_sids", None)  # only needed to query siblings, which the fixture already holds
    (FIXTURES / f"{code}.json").write_text(json.dumps(data, indent=1, default=str))
print(f"Saved {len(set(codes))} fixtures and the index of {len(complaints)} complaints to {FIXTURES}")
