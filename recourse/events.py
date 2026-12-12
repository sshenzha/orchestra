"""Per-case event log. The dashboard (SSE), Slack and the console all read from it."""
from __future__ import annotations

import asyncio
from typing import Any, AsyncIterator

from .models import now_iso, to_dict


class CaseEvents:
    def __init__(self, case_id: str, echo: bool = True):
        self.case_id = case_id
        self.history: list[dict[str, Any]] = []
        self._subscribers: set[asyncio.Queue] = set()
        self.echo = echo

    def emit(self, kind: str, **data: Any) -> dict[str, Any]:
        event = {"kind": kind, "at": now_iso(), "case_id": self.case_id, **to_dict(data)}
        self.history.append(event)
        for q in list(self._subscribers):
            q.put_nowait(event)
        if self.echo:
            msg = data.get("message") or data.get("text") or ""
            who = data.get("party_name") or data.get("party") or ""
            print(f"[{self.case_id}] {kind:<18} {who} {msg}".rstrip())
        return event

    async def stream(self) -> AsyncIterator[dict[str, Any]]:
        q: asyncio.Queue = asyncio.Queue()
        for e in self.history:
            q.put_nowait(e)
        self._subscribers.add(q)
        try:
            while True:
                yield await q.get()
        finally:
            self._subscribers.discard(q)
