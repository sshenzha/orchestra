"""Offline checks of the engine on the saved fixtures: no TuringDB, PolyAI, Claude or Slack needed.

    uv run pytest
"""
from __future__ import annotations

import asyncio
import dataclasses
import json

import pytest

import recourse.case_runner as case_runner
import recourse.channels.simulated as simulated
from recourse.case_runner import CaseRunner
from recourse.config import get_settings
from recourse.goals import build_goal
from recourse.graph import FIXTURES, FixtureGraph
from recourse.models import Answer, PartyResponse
from recourse.narrowing import classify, narrow
from recourse.parties import build_party, route
from recourse.scoring import score

CODES = sorted(f.stem for f in FIXTURES.glob("CP-*.json"))


@pytest.fixture(scope="module")
def settings():
    case_runner.STEP_DELAY_S = 0
    simulated.TURN_DELAY_S = 0
    return dataclasses.replace(get_settings(), poly_api_key=None, anthropic_api_key=None, anthropic_base_url=None,
                               anthropic_auth_token=None, slack_bot_token=None, phones={}, voice_party=None,
                               poly_agent_id=None, poly_outbound_token=None, phone_dry_run=False)


def run_case(settings, code: str, decision: str = "approve") -> case_runner.Case:
    async def go():
        runner = CaseRunner(settings, FixtureGraph(settings))
        case = runner.start(code, trigger="test")
        while not case.task.done():
            await asyncio.sleep(0.01)
            if case.decision is not None and not case.decision.done():
                runner.approve(case.id, decision, "test")
        await case.task
        return case
    return asyncio.run(go())


def events(case) -> dict[str, dict]:
    return {e["kind"]: e for e in case.events.history}


@pytest.mark.parametrize(("text", "kind"), [
    ("Yellowish colour in received product", "quality"),
    ("Hazy diethylene glycol, water 0.11 percent against our incoming limit of 0.10 percent", "quality"),
    ("Delivery two weeks late, contract on-time clause invoked", "delay"),
    ("Seal number did not match documents", "seal"),
    ("Drum damaged in transit", "damage"),
    ("Short delivery", "quantity"),
    ("CoA missing from delivery", "coa"),
    ("Wrong SDS language supplied", "sds"),
    ("Invoice price differs from contract", "billing"),
    ("The product is related to our order", "other"),  # "related" must not read as "late"
])
def test_classify(text, kind):
    assert classify(text)[0] == kind


def test_demo_case_numbers(settings):
    case = run_case(settings, "CP-2602")
    ev = events(case)
    scores = {f["party_name"]: (f["share"], f["confidence"]) for f in ev["scores"]["scores"]}
    assert scores["Halvard Olefins"] == (0.9, 0.92)
    assert scores["Norvane incoming quality control"] == (0.1, 0.61)
    assert scores["Ferrovia Chem Rail"] == (0.0, 0.88)
    assert scores["Unknown"] == (0.0, 1.0)
    claim = ev["claim_drafted"]["claim"]
    assert claim["amount_eur"] == 2_000_000 and claim["counterparty"] == "Halvard Olefins"
    assert round(claim["uncovered_eur"]) == 6_913_461
    stats = {s["label"]: s["value"] for s in ev["radius"]["stats"]}
    assert stats["suspect raw lots"] == "7" and stats["finished lots"] == "81"
    assert stats["customers"] == "122" and stats["countries"] == "20" and stats["invoiced"] == "€14.07m"
    assert "4 other hauliers" in ev["suspects"]["message"] and "120 other customers" in ev["suspects"]["message"]
    called = {e["party_name"] for e in case.events.history if e["kind"] == "call_started"}
    assert called == {"Halvard Olefins", "Ferrovia Chem Rail", "Elvaston Cosmetics", "Pellar Home Care"}


@pytest.mark.parametrize("code", CODES)
def test_every_fixture_runs_and_explains_itself(settings, code):
    ev = events(run_case(settings, code))
    assert "case_error" not in ev
    scores = ev["scores"]["scores"]
    assert abs(sum(f["share"] for f in scores) - 1) < 0.02
    for f in scores:
        if f["party_sid"] != "unknown" and f["share"] > 0:
            assert f["evidence_ids"] and f["rationale"], f
    for s in ev["suspects"]["suspects"]:
        assert s["evidence"], f"{s['name']} has no evidence for its decision"


def test_plant_fault_gives_work_items_not_a_claim(settings):
    hazy = events(run_case(settings, "CP-2601"))
    assert "claim_drafted" not in hazy and "no_claim" in hazy
    lead = max(hazy["scores"]["scores"], key=lambda f: f["share"])
    assert lead["party_sid"] == "internal:norvane_plant_ops"
    late = events(run_case(settings, "CP-2770"))
    assert "no_calls" in late
    assert max(late["scores"]["scores"], key=lambda f: f["share"])["party_sid"] == "internal:norvane_maintenance"


def _demo_scores(settings, answers: dict[str, dict[str, Answer]]):
    inv = FixtureGraph(settings).investigate("CP-2602")
    nar = narrow(inv)
    goals = {s.sid: build_goal(s, inv, nar.category, settings.company) for s in nar.to_call}
    responses = {sid: PartyResponse(sid, "completed", "test", answers=a) for sid, a in answers.items()}
    return {f.party_sid: (f.share, f.confidence) for f in score(nar.suspects, responses, goals)}


def test_role_card_twists(settings):
    """The judges' twists in docs/demo-roles.md must move the scores the way the cards say."""
    yes = {"cleaning": Answer("cleaning", "Yes", True), "seals": Answer("seals", "Yes", True)}
    denied = _demo_scores(settings, {"supplier:halvard": {"incident": Answer("incident", "No incident", False)},
                                     "carrier:2": yes})
    assert denied["supplier:halvard"] == (0.6, 0.5)
    broken = _demo_scores(settings, {"supplier:halvard": {"incident": Answer("incident", "Yes", True)},
                                     "carrier:2": {**yes, "seals": Answer("seals", "A seal was broken", False)}})
    assert broken["carrier:2"] == (0.23, 0.65)


def test_phones_by_role_go_to_the_first_party_of_that_role(settings):
    inv = FixtureGraph(settings).investigate("CP-2602")
    nar = narrow(inv)
    parties = [build_party(s, build_goal(s, inv, nar.category, settings.company), nar.category) for s in nar.to_call]
    route(parties, dataclasses.replace(settings, phones={"customer": "+447700900003", "carrier:2": "+447700900002"}))
    phoned = {p.sid: p.phone for p in parties if p.channel == "polyai_phone"}
    assert phoned == {"carrier:2": "+447700900002", "customer:c9": "+447700900003"}


def test_resolve_what_a_caller_says(settings):
    runner = CaseRunner(settings, FixtureGraph(settings))
    assert asyncio.run(runner.resolve_complaint("D L 8 0 9 0 8 0")) == "CP-2602"
    assert asyncio.run(runner.resolve_complaint("cp 2601")) == "CP-2601"
    assert asyncio.run(runner.resolve_complaint("Tessaro Fibres", "hazy glycol")) == "CP-2601"


def test_fixture_index_lists_every_complaint():
    assert len(json.loads((FIXTURES / "complaints.json").read_text())) == 175
