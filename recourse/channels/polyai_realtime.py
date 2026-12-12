"""PolyAI Dialog-RSN-1 realtime session (WebSocket, OpenAI Realtime style events).

From docs.poly.ai/dialog-rsn-1: connect to wss://api.studio.poly.ai/v1/realtime with the key in
the X-API-KEY header, wait for session.created, send session.update (instructions, tools,
output_modalities), then add user items and request responses. Tool calls arrive as
response.function_call_arguments.done; answer with a function_call_output item and a new
response.create (a tool result does not start a response on its own).

Needs websockets>=14 (older versions use extra_headers and raise TypeError).
"""
from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable

ToolHandler = Callable[[str, dict], Awaitable[str]]


class PolyError(RuntimeError):
    pass


class PolySession:
    def __init__(self, url: str, api_key: str, instructions: str, tools: list[dict],
                 on_tool: ToolHandler, modalities: tuple[str, ...] = ("text",), session_extra: dict | None = None,
                 timeout_s: float = 30):
        self.url, self.api_key = url, api_key
        self.instructions, self.tools, self.on_tool = instructions, tools, on_tool
        self.modalities = list(modalities)
        self.session_extra = session_extra or {}
        self.timeout_s = timeout_s
        self.ws = None

    async def __aenter__(self) -> PolySession:
        import ssl

        import certifi
        import websockets

        # Some Python installs (python.org, pyenv) ship without a CA bundle; certifi's works everywhere.
        tls = ssl.create_default_context(cafile=certifi.where()) if self.url.startswith("wss://") else None
        self.ws = await websockets.connect(self.url, additional_headers={"X-API-KEY": self.api_key},
                                           open_timeout=10, max_size=None, ssl=tls)
        first = await self._recv()
        if first.get("type") != "session.created":
            raise PolyError(f"expected session.created, got {first.get('type')}: {first}")
        session = {"instructions": self.instructions, "tools": self.tools, "output_modalities": self.modalities,
                   **self.session_extra}
        await self.send({"type": "session.update", "session": session})
        while True:
            ev = await self._recv()
            if ev.get("type") == "session.updated":
                break
            if ev.get("type") == "error":
                raise PolyError(f"session.update refused: {ev.get('error', {}).get('message')}")
        return self

    async def __aexit__(self, *exc) -> None:
        if self.ws:
            await self.ws.close()

    async def send(self, event: dict) -> None:
        await self.ws.send(json.dumps(event))

    async def _recv(self) -> dict:
        raw = await asyncio.wait_for(self.ws.recv(), self.timeout_s)
        return json.loads(raw)

    async def add_user_text(self, text: str) -> None:
        await self.send({"type": "conversation.item.create",
                         "item": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": text}]}})

    async def respond(self, user_text: str | None = None) -> str:
        """Text mode: add the user's words, get the agent's whole reply, running any tool calls on the way."""
        if user_text is not None:
            await self.add_user_text(user_text)
        await self.send({"type": "response.create"})
        pending, text = 1, []
        while pending:
            ev = await self._recv()
            t = ev.get("type")
            if t == "response.output_text.delta":
                text.append(ev.get("delta", ""))
            elif t == "response.function_call_arguments.done":
                await self._tool(ev)
                await self.send({"type": "response.create"})
                pending += 1
            elif t == "response.done":
                pending -= 1
            elif t == "error":
                raise PolyError(ev.get("error", {}).get("message", "unknown PolyAI error"))
        return "".join(text).strip()

    async def _tool(self, ev: dict) -> None:
        try:
            args = json.loads(ev.get("arguments") or "{}")
        except json.JSONDecodeError:
            args = {}
        output = await self.on_tool(ev.get("name", ""), args)
        await self.send({"type": "conversation.item.create",
                         "item": {"type": "function_call_output", "call_id": ev.get("call_id"), "output": output}})


async def check_key(url: str, api_key: str) -> str:
    """Smallest possible round trip, used by scripts/check_polyai.py."""
    async def no_tools(name: str, args: dict) -> str:
        return "{}"

    async with PolySession(url, api_key, "Reply in five words or fewer.", [], no_tools) as s:
        return await s.respond("Say hello to the Recourse team.")
