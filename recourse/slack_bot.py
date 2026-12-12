"""Slack app in Socket Mode (no public URL): start a case and approve it.

Start a case: `/recourse CP-2602`, or mention the bot with a complaint code.
Approve: buttons on the approval message.

Slack app setup: enable Socket Mode (app token with connections:write), add the slash command
/recourse, subscribe to app_mention, enable Interactivity, and give the bot chat:write,
commands and app_mentions:read. Then put the tokens and channel id in .env.
"""
from __future__ import annotations

import re

from slack_bolt.adapter.socket_mode.async_handler import AsyncSocketModeHandler
from slack_bolt.async_app import AsyncApp

from .claims import eur

CODE = re.compile(r"CP-\d{3,5}", re.I)


class SlackBot:
    def __init__(self, settings, runner):
        self.settings, self.runner = settings, runner
        self.app = AsyncApp(token=settings.slack_bot_token)
        self._wire()

    async def start(self) -> None:
        await AsyncSocketModeHandler(self.app, self.settings.slack_app_token).start_async()

    def _start_case(self, text: str, who: str) -> str:
        m = CODE.search(text or "")
        code = m.group(0).upper() if m else "CP-2602"
        case = self.runner.start(code, trigger=f"Slack ({who})")
        return f"Started case {case.id} for complaint {code}. Watch it at http://localhost:8000/?case={case.id}"

    def _wire(self) -> None:
        app = self.app

        @app.command("/recourse")
        async def cmd(ack, command, respond):
            await ack()
            await respond(self._start_case(command.get("text", ""), command.get("user_name", "someone")))

        @app.event("app_mention")
        async def mention(event, say):
            await say(self._start_case(event.get("text", ""), event.get("user", "someone")))

        @app.action("recourse_approve")
        async def approve(ack, body, client):
            await ack()
            await self._decide(body, client, "approve")

        @app.action("recourse_reject")
        async def reject(ack, body, client):
            await ack()
            await self._decide(body, client, "reject")

    async def _decide(self, body, client, decision: str) -> None:
        case_id = body["actions"][0]["value"]
        user = body["user"].get("name") or body["user"]["id"]
        ok = self.runner.approve(case_id, decision, f"{user} in Slack")
        verb = "Approved" if decision == "approve" else "Rejected"
        await client.chat_update(channel=body["channel"]["id"], ts=body["message"]["ts"],
                                 text=f"{verb} by {user}" if ok else "This case is no longer waiting for approval.",
                                 blocks=[])

    async def request_approval(self, case, items: list[str], claim) -> None:
        lines = "\n".join(f"- {i}" for i in items)
        head = f"*Recourse case {case.id}* (complaint {case.complaint_code}) needs your approval:\n{lines}"
        if claim:
            head += f"\nClaim: {eur(claim.amount_eur)} against {claim.counterparty}, reply due {claim.deadline}."
        await self.app.client.chat_postMessage(
            channel=self.settings.slack_channel_id, text=head,
            blocks=[
                {"type": "section", "text": {"type": "mrkdwn", "text": head}},
                {"type": "actions", "elements": [
                    {"type": "button", "style": "primary", "text": {"type": "plain_text", "text": "Approve"},
                     "action_id": "recourse_approve", "value": case.id},
                    {"type": "button", "style": "danger", "text": {"type": "plain_text", "text": "Reject"},
                     "action_id": "recourse_reject", "value": case.id},
                ]},
            ],
        )
