"""Slack app in Socket Mode (no public URL): start a case, watch it work in a thread, approve it.

    /recourse CP-2602                  or   @Recourse yellow MEG from Brennmoor

The bot stays quiet: one reply in the thread ("On it — case <id> opened. In progress."), then only
"Needs your approval: open Tasks" (Approve / Reject buttons, broadcast to the channel) and "Done: <outcome>".
Every step is on the dashboard instead. With workflows wired in (app.py), the text is ranked against the stored
workflows and the best one runs (e.g. phone_verified_claim for "handle this ticket ... DL-809080 arrived yellow").

Setup: slack/SETUP.md (create the app from slack/manifest.yaml). Slack is never allowed to stall or crash a case:
every Slack call is wrapped, and the case runs on its own task whatever happens here.
"""
from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass, field
from typing import Any

from .narrowing import eur

HELP = ("I need a complaint to investigate. Try `@Recourse CP-2602` or `/recourse yellow MEG from Brennmoor PET` "
        "(a complaint code, a delivery number like DL-809080, or the customer's name).")
DECISION_LABEL = {"contact": "cause", "contain": "containment"}
QUIET = {"turn", "answer", "trace_source", "case_started", "call_started", "approval_requested", "slack_failed"}


@dataclass
class Thread:
    """One case's Slack thread: the top-level message and what we know so far."""
    case_id: str
    channel: str
    ts: str  # the thread replies go in
    title: str
    head_ts: str = ""  # our "On it" message, whose status line is edited in place
    label: str = ""
    hops: list[str] = field(default_factory=list)
    called: set[str] = field(default_factory=set)
    phone_status: dict[str, str] = field(default_factory=dict)
    written: int = 0
    approval_ready: asyncio.Event = field(default_factory=asyncio.Event)


def short(text: Any, n: int = 160) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def progress(ev: dict, t: Thread) -> tuple[str | None, str | None]:
    """(thread line, new status for the top message) for one case event. None means stay quiet."""
    kind = ev.get("kind")
    msg = ev.get("message") or ""
    who = ev.get("party_name") or ev.get("party") or ""
    if kind == "classified":
        t.label = ev.get("label") or ""
    elif kind == "trace_hop":
        t.hops.append(str(ev.get("code") or ev.get("label") or ""))
    elif kind == "radius":
        path = " → ".join(h for h in t.hops if h)
        kind_txt = f"{t.label}. " if t.label else ""
        return (f":mag: *Trace done.* {kind_txt}{path}\nRecall radius: {short(msg.replace(' -> ', ' → '), 220)}",
                "Narrowing suspects…")
    elif kind == "suspects":
        call = [s for s in ev.get("suspects") or [] if s.get("decision") in DECISION_LABEL]
        t.called = {s.get("sid") for s in call}
        if not call:
            return f"*Narrowed.* Nobody needs a call. {short(msg, 300)}", "Records explain it — no calls"
        names = ", ".join(f"{s.get('name')} ({DECISION_LABEL[s['decision']]})" for s in call)
        line = (f":telephone_receiver: *Calling {len(call)} parties at once:* {names}\n"
                f"Not calling: {short(msg.removeprefix('Not called: '), 300)}")
        return line, f"Calling {len(call)} parties…"
    elif kind == "call_started":
        if ev.get("party") not in t.called:  # announced in the shortlist already
            return f"Calling {who}.", None
    elif kind in ("call_dialling", "call_live"):
        return f":telephone_receiver: {who}: {short(msg)}", None
    elif kind == "call_status":
        status = ev.get("status") or msg
        if t.phone_status.get(ev.get("party", "")) == status:
            return None, None
        t.phone_status[ev.get("party", "")] = status
        return f"{who}: call {status}", None
    elif kind == "channel_fallback":
        return f"{who}: {short(msg)}", None
    elif kind == "call_ended":
        answers = [a.get("answer") for a in (ev.get("answers") or {}).values() if isinstance(a, dict)]
        summary = ev.get("summary") or ""
        gist = summary if summary and "Scripted call" not in summary else (answers[0] if answers else summary)
        if ev.get("status") == "completed":
            return f":white_check_mark: {who}: call done. {short(gist)}", None
        return f":warning: {who}: call {ev.get('status')}. {short(gist)}", None
    elif kind == "no_calls":
        return msg, None
    elif kind == "scores":
        rows = [f for f in ev.get("scores") or []  # parties called only for containment add nothing at 0%
                if f.get("share") or not str(f.get("party_sid")).startswith(("unknown", "customer:"))]
        rows.sort(key=lambda f: -(f.get("share") or 0))
        parts = " · ".join(f"{f.get('party_name')} {f.get('share', 0):.0%} (conf {f.get('confidence', 0):.2f})"
                           for f in rows)
        return f":bar_chart: *Fault:* {parts}", "Scoring fault…"
    elif kind == "claim_drafted":
        c = ev.get("claim") or {}
        extra = (f" {eur(c['uncovered_eur'])} above the liability cap referred to the insurer."
                 if c.get("uncovered_eur") else "")
        return f":page_facing_up: *Claim drafted:* {short(msg)}.{extra}", None
    elif kind in ("no_claim", "notices_drafted", "writeback_failed"):
        return short(msg, 240), None
    elif kind == "writeback":
        t.written = len(ev.get("written") or [])
        return (f"Audit trail: {short(msg)}" if t.written else None), None
    elif kind == "approval_decided":
        if ev.get("decision") == "timeout":
            return "Nobody decided in time; the claim is on hold.", "On hold — no decision"
    elif kind == "case_closed":
        trail = " Decision written to the audit trail in TuringDB." if t.written else ""
        return f":checkered_flag: *Done.* {short(msg, 240)}.{trail}", None
    elif kind == "case_error":
        return f":warning: The case stopped: {short(msg, 240)}", "Failed — see thread"
    return None, None


def quiet_line(ev: dict, t: Thread) -> tuple[str | None, str | None]:
    """(thread line, status for our message) in quiet mode: only the outcome and failures reach the thread."""
    kind, msg = ev.get("kind"), ev.get("message") or ""
    if kind == "writeback":
        t.written = len(ev.get("written") or [])
    elif kind == "call_started":
        return None, "In progress: calling"
    elif kind == "approval_decided" and ev.get("decision") == "timeout":
        return "Nobody decided in time; the claim is on hold.", "On hold — no decision"
    elif kind == "case_closed":
        return f":checkered_flag: *Done:* {short(msg, 240)}", "Done"
    elif kind == "case_error":
        return f":warning: The case stopped: {short(msg, 240)}", "Failed — see thread"
    return None, None


class SlackBot:
    def __init__(self, settings, runner, client=None, workflows=None):
        """client: a Slack web client; tests pass a fake one and get no Bolt app (no tokens needed).
        workflows: a recourse.workflows.runner.WorkflowRunner; requests then run the best-ranked workflow."""
        self.settings, self.runner, self.workflows = settings, runner, workflows
        self.threads: dict[str, Thread] = {}
        self.app = None
        if client is None:
            from slack_bolt.async_app import AsyncApp

            self.app = AsyncApp(token=settings.slack_bot_token)
            client = self.app.client
            try:
                from slack_sdk.http_retry.builtin_async_handlers import AsyncRateLimitErrorRetryHandler

                client.retry_handlers.append(AsyncRateLimitErrorRetryHandler(max_retry_count=2))
            except Exception as exc:  # noqa: BLE001
                print(f"[slack] no rate-limit retries: {exc}")
            self._wire()
        self.client = client

    async def start(self) -> None:
        from slack_bolt.adapter.socket_mode.async_handler import AsyncSocketModeHandler

        await AsyncSocketModeHandler(self.app, self.settings.slack_app_token).start_async()

    def base_url(self) -> str:
        return getattr(self.settings, "public_url", None) or "http://localhost:8000"

    def case_url(self, case_id: str) -> str:
        return f"{self.base_url()}/?case={case_id}"

    def tasks_url(self) -> str:
        return f"{self.base_url()}/?view=tasks"

    # ---------- Slack calls that never raise ----------

    async def _post(self, channel: str, text: str, **kw) -> str | None:
        try:
            resp = await self.client.chat_postMessage(channel=channel, text=text, unfurl_links=False, **kw)
            return resp["ts"]
        except Exception as exc:  # noqa: BLE001
            print(f"[slack] post failed: {exc}")
            return None

    async def _update(self, channel: str, ts: str, text: str, **kw) -> None:
        try:
            await self.client.chat_update(channel=channel, ts=ts, text=text, **kw)
        except Exception as exc:  # noqa: BLE001
            print(f"[slack] update failed: {exc}")

    # ---------- trigger ----------

    async def handle_request(self, text: str, user: str, channel: str, reply_ts: str | None = None,
                             on_help=None) -> str | None:
        """A person asked for an investigation. Acknowledge at once, start the case, follow it in a thread.
        Returns the case id, or None when the text named no complaint (a help line is posted instead)."""
        text = re.sub(r"<@[A-Z0-9]+>", "", text or "").strip()
        code = None
        workflow = self._pick_workflow(text)
        if text and text.lower() not in ("help", "?"):
            try:
                code = await self.runner.resolve_complaint(text, fallback=False)
            except Exception as exc:  # noqa: BLE001
                print(f"[slack] resolve failed: {exc}")
        if not code and not workflow:
            if on_help:
                await on_help(HELP)
            else:
                await self._post(channel, HELP, **({"thread_ts": reply_ts} if reply_ts else {}))
            return None
        trigger = f"Slack ({user})" if user else "Slack"
        if workflow:
            run = self.workflows.start(workflow, text, complaint=code, trigger=trigger)
            case = self.runner.cases[run["case_id"]]
        else:
            case = self.runner.start(code, trigger=trigger, trigger_text=text)
        title = f"On it — case {case.id} opened" + (f" for <@{user}>" if user else "") + ". I'll let you know."
        head = self._head(title, case.id, "In progress")
        ts = await self._post(channel, head, **({"thread_ts": reply_ts} if reply_ts else {}))
        if ts:
            self._follow(case, Thread(case.id, channel, reply_ts or ts, title, head_ts=ts))
        return case.id

    def _pick_workflow(self, text: str) -> str | None:
        """The best stored workflow for this text, or None (then the plain case runner handles it)."""
        if not self.workflows or not text:
            return None
        try:
            from .workflows.planner import rank_workflows

            ranked = rank_workflows(text, workflows=self.workflows.store.list_workflows())
        except Exception as exc:  # noqa: BLE001
            print(f"[slack] workflow ranking failed: {exc}")
            return None
        return ranked[0]["workflow_id"] if ranked and ranked[0]["score"] > 0 else None

    def _head(self, title: str, case_id: str, status: str) -> str:
        return f"{title}\n*Status:* {status}  ·  <{self.case_url(case_id)}|Open case {case_id} on the dashboard>"

    def _follow(self, case, thread: Thread, skip: int = 0) -> None:
        self.threads[case.id] = thread
        task = asyncio.create_task(self._run_thread(case, thread, skip))
        task.add_done_callback(lambda t: t.cancelled() or (t.exception() and print(f"[slack] thread: {t.exception()}")))

    async def _run_thread(self, case, t: Thread, skip: int = 0) -> None:
        """Turn the case's events into thread replies until the case ends. Never touches the case itself."""
        seen = 0
        try:
            async for ev in case.events.stream():
                seen += 1
                if seen <= skip:
                    continue
                kind = ev.get("kind")
                line, status = quiet_line(ev, t)
                if kind == "approval_requested":
                    status = "Waiting for your approval"
                elif kind == "approval_decided" and ev.get("by") == "auto":
                    status = "Done — auto-approved (high confidence, below the approval limit)"
                elif kind == "approval_decided" and ev.get("decision") in ("approve", "reject"):
                    status = f"{'Approved' if ev['decision'] == 'approve' else 'Rejected'} by {ev.get('by')}"
                if line:
                    await self._post(t.channel, line, thread_ts=t.ts)
                if status and t.head_ts:
                    await self._update(t.channel, t.head_ts, self._head(t.title, case.id, status))
                if kind == "approval_requested":
                    t.approval_ready.set()  # earlier lines are posted; the approval message can follow them
                if kind in ("case_closed", "case_error"):
                    break
        except Exception as exc:  # noqa: BLE001
            print(f"[slack] following case {case.id} failed: {exc}")
        finally:
            t.approval_ready.set()

    # ---------- approval ----------

    async def request_approval(self, case, items: list[str], claim) -> None:
        """Called by the case runner. Posts Approve / Reject in the case's thread (broadcast to the channel), or as a
        new channel message for cases started elsewhere, which then gets its own thread for the outcome."""
        try:
            await self._request_approval(case, items, claim)
        except Exception as exc:  # noqa: BLE001
            print(f"[slack] approval request failed: {exc}")

    async def _request_approval(self, case, items: list[str], claim) -> None:
        lines = "\n".join(f"• {short(i, 220)}" for i in items)
        head = (f":raised_hand: *Needs your approval:* <{self.tasks_url()}|open Tasks> · case {case.id}"
                + (f" (complaint {case.complaint_code})" if case.complaint_code else "") + f"\n{lines}")
        if claim:
            head += f"\nClaim: {eur(claim.amount_eur)} against {claim.counterparty}, reply due {claim.deadline}."
        head += f"\n<{self.case_url(case.id)}|Evidence on the dashboard>"
        blocks = [
            {"type": "section", "text": {"type": "mrkdwn", "text": head}},
            {"type": "actions", "elements": [
                {"type": "button", "style": "primary", "text": {"type": "plain_text", "text": "Approve"},
                 "action_id": "recourse_approve", "value": case.id},
                {"type": "button", "style": "danger", "text": {"type": "plain_text", "text": "Reject"},
                 "action_id": "recourse_reject", "value": case.id},
            ]},
        ]
        t = self.threads.get(case.id)
        if t:
            try:
                await asyncio.wait_for(t.approval_ready.wait(), 10)
            except TimeoutError:
                pass
            await self._post(t.channel, head, blocks=blocks, thread_ts=t.ts, reply_broadcast=True)
            return
        channel = self.settings.slack_channel_id
        ts = await self._post(channel, head, blocks=blocks)
        if ts:  # follow the rest of this case (decision, outcome) in the approval message's thread
            self._follow(case, Thread(case.id, channel, ts, head), skip=len(case.events.history))

    async def decide(self, case_id: str, user_id: str, user_name: str, channel: str, ts: str,
                     original: str, decision: str) -> None:
        ok = self.runner.approve(case_id, decision, f"{user_name} in Slack")
        verb = ":white_check_mark: Approved" if decision == "approve" else ":x: Rejected"
        note = f"*{verb} by <@{user_id}>.*" if ok else "_This case is no longer waiting for approval._"
        text = f"{original}\n{note}" if original else note
        await self._update(channel, ts, text, blocks=[{"type": "section", "text": {"type": "mrkdwn", "text": text}}])

    # ---------- Bolt wiring ----------

    def _wire(self) -> None:
        app = self.app

        @app.command("/recourse")
        async def cmd(ack, command, respond):
            await ack()
            channel = command.get("channel_id") or self.settings.slack_channel_id
            try:
                case_id = await self.handle_request(command.get("text", ""), command.get("user_id", ""), channel,
                                                    on_help=respond)
                if case_id and case_id not in self.threads:  # could not post in that channel (private, bot not in it)
                    await respond(f"Started case {case_id}: {self.case_url(case_id)}")
            except Exception as exc:  # noqa: BLE001
                print(f"[slack] /recourse failed: {exc}")

        @app.event("app_mention")
        async def mention(event):
            try:
                await self.handle_request(event.get("text", ""), event.get("user", ""), event["channel"],
                                          reply_ts=event.get("thread_ts") or event.get("ts"))
            except Exception as exc:  # noqa: BLE001
                print(f"[slack] mention failed: {exc}")

        async def on_click(ack, body, decision):
            await ack()
            try:
                user = body.get("user") or {}
                message = body.get("message") or {}
                original = ""
                for b in message.get("blocks") or []:
                    if b.get("type") == "section":
                        original = (b.get("text") or {}).get("text", "")
                        break
                original = original.split("\n<http")[0] if original else message.get("text", "")
                await self.decide(body["actions"][0]["value"], user.get("id", ""),
                                  user.get("name") or user.get("username") or user.get("id", "someone"),
                                  (body.get("channel") or {}).get("id") or (body.get("container") or {}).get("channel_id"),
                                  message.get("ts") or (body.get("container") or {}).get("message_ts"),
                                  original, decision)
            except Exception as exc:  # noqa: BLE001
                print(f"[slack] decision failed: {exc}")

        @app.action("recourse_approve")
        async def approve(ack, body):
            await on_click(ack, body, "approve")

        @app.action("recourse_reject")
        async def reject(ack, body):
            await on_click(ack, body, "reject")
