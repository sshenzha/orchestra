"""Save a complaint's graph investigation to data/fixtures so the demo runs if TuringDB is down.

    python scripts/snapshot_fixture.py CP-2602
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from recourse.config import ROOT, get_settings  # noqa: E402
from recourse.graph import GraphClient  # noqa: E402

code = sys.argv[1] if len(sys.argv) > 1 else "CP-2602"
data = GraphClient(get_settings()).investigate(code)
out = ROOT / "data" / "fixtures" / f"{code}.json"
out.write_text(json.dumps(data, indent=1, default=str))
print(f"Saved {out}")
