"""Thin wrapper over the Anthropic SDK. Every call has a timeout and returns None on failure,
so callers always have a deterministic fallback."""
from __future__ import annotations

import asyncio
from typing import Any

from .config import Settings


class LLM:
    def __init__(self, settings: Settings, timeout_s: float = 30):
        self.settings = settings
        self.timeout_s = timeout_s
        self.client = None
        if settings.has_claude:
            try:
                import anthropic

                # Behind a proxy such as LiteLLM the key may be a Bearer token, or not needed at all;
                # the SDK refuses to send a request with no credential, hence the placeholder.
                key = settings.anthropic_api_key or (None if settings.anthropic_auth_token else "unused")
                self.client = anthropic.AsyncAnthropic(api_key=key, auth_token=settings.anthropic_auth_token,
                                                       base_url=settings.anthropic_base_url)
            except Exception as exc:  # noqa: BLE001
                print(f"[llm] Anthropic SDK unavailable: {exc}")

    @property
    def available(self) -> bool:
        return self.client is not None

    async def structured(self, system: str, prompt: str, name: str, schema: dict, max_tokens: int = 4000) -> dict | None:
        """Ask for exactly one tool call and return its input; None if the model answers without it."""
        if not self.client:
            return None
        try:
            # Current Claude models reject a forced tool_choice ("tool"/"any") with a 400, so ask in the prompt.
            msg = await asyncio.wait_for(
                self.client.messages.create(
                    model=self.settings.anthropic_model,
                    max_tokens=max_tokens,
                    system=system,
                    tools=[{"name": name, "description": f"Return the {name} result.", "input_schema": schema}],
                    tool_choice={"type": "auto"},
                    messages=[{"role": "user", "content": f"{prompt}\n\nReply only by calling the {name} tool."}],
                ),
                self.timeout_s,
            )
            for block in msg.content:
                if getattr(block, "type", "") == "tool_use":
                    return dict(block.input)
        except Exception as exc:  # noqa: BLE001
            print(f"[llm] structured call failed: {exc}")
        return None

    async def text(self, system: str, messages: list[dict[str, Any]], max_tokens: int = 1024) -> str | None:
        if not self.client:
            return None
        try:
            msg = await asyncio.wait_for(
                self.client.messages.create(model=self.settings.anthropic_model, max_tokens=max_tokens,
                                            system=system, messages=messages),
                self.timeout_s,
            )
            return "".join(getattr(b, "text", "") for b in msg.content).strip() or None
        except Exception as exc:  # noqa: BLE001
            print(f"[llm] text call failed: {exc}")
            return None
