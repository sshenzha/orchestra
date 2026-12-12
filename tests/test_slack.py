"""The Slack bot against a fake Slack client: no tokens, no network.

    uv run pytest tests/test_slack.py
"""
from __future__ import annotations

import asyncio
import dataclasses

from recourse import case_runner
from recourse.case_runner import CaseRunner
from recourse.channels import simulated
from recourse.config import get_settings
from recourse.graph import FixtureGraph
from recourse.slack_bot import HELP, SlackBot


class FakeSlack:
    def __init__(self, fail: bool = False):
        self.posts: list[dict] = []
        self.updates: list[dict] = []
        self.fail = fail

    async def chat_postMessage(self, **kw):
        if self.fail:
            raise RuntimeError("slack is down")
        self.posts.append(kw)
        return {"ts": f"1700000000.{len(self.posts):06d}"}

    async def chat_update(self, **kw):
        if self.fail:
            raise RuntimeError("slack is down")
        self.updates.append(kw)
        return {"ok": True}


def make_settings():
    case_runner.STEP_DELAY_S = 0
    simulated.TURN_DELAY_S = 0
    return dataclasses.replace(get_settings(), poly_api_key=None, anthropic_api_key=None, anthropic_base_url=None,
                               anthropic_auth_token=None, slack_bot_token=None, slack_channel_id="C1", phones={},
                               voice_party=None, poly_agent_id=None, poly_outbound_token=None, phone_dry_run=False,
                               writeback=False, public_url="http://demo.test")


def run_from_slack(text: str, fail: bool = False, click: bool = True):
    async def go():
        settings = make_settings()
        runner = CaseRunner(settings, FixtureGraph(settings))
        slack = FakeSlack(fail)
        bot = SlackBot(settings, runner, client=slack)
        runner.notifier = bot
        case_id = await bot.handle_request(f"<@UBOT> {text}", "U42", "C1", reply_ts="1.0")
        if not case_id:
            return slack, None
        case = runner.cases[case_id]
        while not case.task.done():
            await asyncio.sleep(0.01)
            approval = next((p for p in slack.posts if p.get("blocks")), None)
            if click and case.decision is not None and not case.decision.done():
                if approval:
                    await bot.decide(case_id, "U42", "rasal", "C1", "ts-approval", approval["text"], "approve")
                elif fail:
                    runner.approve(case_id, "approve", "dashboard")
        await case.task
        await asyncio.sleep(0.05)  # let the thread follower drain
        return slack, case
    return asyncio.run(go())


def test_thread_progress_for_demo_case():
    slack, case = run_from_slack("yellow MEG from Brennmoor PET")
    assert case.complaint_code == "CP-2602" and case.status == "closed"
    top, *replies = slack.posts
    assert "On it" in top["text"] and "CP-2602" in top["text"] and f"http://demo.test/?case={case.id}" in top["text"]
    assert "thread_ts" not in top
    assert all(r.get("thread_ts") == "1700000000.000001" for r in replies)
    text = "\n".join(r["text"] for r in replies)
    for want in ("Trace done", "CP-2602 → DL-809080", "Calling 4 parties at once", "Halvard Olefins (cause)",
                 "4 other hauliers", "Halvard Olefins: call done", "Fault:", "Halvard Olefins 90% (conf 0.92)",
                 "Claim drafted", "EUR 2,000,000", "needs your approval", "Done."):
        assert want in text, want
    assert "Hello, this is an AI agent" not in text  # per-turn transcript stays out of Slack
    approval = next(r for r in replies if r.get("blocks"))
    assert approval["reply_broadcast"] is True
    # the approval comes after the claim line, not before it
    order = [r["text"] for r in replies]
    assert next(i for i, t in enumerate(order) if "Claim drafted" in t) < order.index(approval["text"])
    statuses = [u["text"] for u in slack.updates if u.get("ts") == "1700000000.000001"]
    assert any("Calling 4 parties" in s for s in statuses)
    assert any("Waiting for your approval" in s for s in statuses)
    assert "Approved by rasal in Slack" in statuses[-1]
    clicked = next(u for u in slack.updates if u.get("ts") == "ts-approval")
    assert "Approved by <@U42>" in clicked["text"]
    assert len(replies) <= 16  # short thread, not a transcript


def test_unknown_text_gets_help():
    slack, case = run_from_slack("what's the weather")
    assert case is None
    assert slack.posts == [{"channel": "C1", "text": HELP, "unfurl_links": False, "thread_ts": "1.0"}]


def test_slack_outage_never_stalls_the_case():
    _, case = run_from_slack("CP-2602", fail=True)
    assert case.status == "closed"


def test_slack_outage_with_approval_still_closes():
    async def go():
        settings = make_settings()
        runner = CaseRunner(settings, FixtureGraph(settings))
        bot = SlackBot(settings, runner, client=FakeSlack(fail=True))
        runner.notifier = bot
        case = runner.start("CP-2602", trigger="dashboard")
        while not case.task.done():
            await asyncio.sleep(0.01)
            if case.decision is not None and not case.decision.done():
                runner.approve(case.id, "approve", "dashboard")
        await case.task
        return case
    assert asyncio.run(go()).status == "closed"
