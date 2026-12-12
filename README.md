# Recourse

Finds who in a supply chain caused a failure and gets the money back. Built at the Orchestra Hackathon, London, 12 December 2026.
Read `docs/functional-spec.md` for the pitch version (problem, impact, solution, five use cases), `docs/recourse-spec.md` for the full product spec and `CLAUDE.md` for the build brief.

## How a case runs

1. **Trace** (TuringDB). Complaint, delivery, finished lot, ethylene oxide lot, raw ethylene lot, supplier site, supplier. Then the recall radius.
2. **Narrow** (`recourse/narrowing.py`). Compare faulty with good: raw lots from the same site in the same weeks, other crackers, which hauliers carried the complaints, plant alarms on the lots. Only parties the graph cannot clear are called. Internal teams get a ticket, not a call.
3. **Contact in parallel** (`recourse/channels/`). Supplier and complaint haulier to find the cause, top two customers for containment.
4. **Score** (`recourse/scoring.py`). Fault share, confidence and evidence ids per party. "Unknown" is a valid share.
5. **Approve**. Anything under 0.85 confidence or over EUR 5,000 goes to a person, in Slack or on the dashboard.
6. **Claim and write back**. Claim within the contract cap, customer notices, and `Agent`, `AgentAction` and `WorkItem` nodes in one TuringDB change.

For CP-2602 the live graph gives: 7 raw lots (9,760 t, 6 to 19 May), 18 EO lots, 81 finished lots, 226 deliveries, 122 customers, 20 countries, EUR 14.07m invoiced.

## Run it

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# TuringDB with the hackathon graphs, in a separate folder
git clone https://github.com/turing-db/orchestra-datasets ../orchestra-datasets
(cd ../orchestra-datasets && ./start.sh)

cp .env.example .env    # then fill it in (POLY_API_KEY is already there)
python scripts/check_polyai.py           # does the PolyAI key work?
python scripts/run_case.py CP-2602       # one case in the terminal
uvicorn recourse.app:app --port 8000     # dashboard at http://localhost:8000
```

Nothing is required except Python: with no TuringDB it uses `data/fixtures/CP-2602.json`, with no PolyAI key the calls are scripted, with no Anthropic key the parties use the scripted answers in `data/parties.yaml`.

Claude calls can go through a proxy that speaks the Anthropic Messages API, such as LiteLLM: set `ANTHROPIC_BASE_URL`, the proxy's key in `ANTHROPIC_API_KEY` (or `ANTHROPIC_AUTH_TOKEN` for a Bearer token), and a model name the proxy serves in `ANTHROPIC_MODEL`.

## Voice: PolyAI

What the docs say, and what we use:

| Route | Status | Used for |
| --- | --- | --- |
| Dialog-RSN-1 realtime, `wss://api.studio.poly.ai/v1/realtime`, header `X-API-KEY` | Self-serve with the key | Our side of every call. Text mode for the simulated parties, audio mode for the live one |
| Agents API outbound calls, `POST /v1/agents/{id}/telephony/outbound-calls`, header `X-API-KEY` | PolyAI must enable outbound calling for the agent | `polyai_phone` channel: a judge's mobile rings |

- **Real phone calls (the planned demo):** a teammate phones the complaint in to a PolyAI number, and PolyAI rings each judge who plays a stakeholder. Setup, prompts and function code for Agent Studio are in `polyai/README.md`; role cards are in `docs/demo-roles.md`. Only parties listed in `RECOURSE_PHONES` get a real call. Rehearse without PolyAI: `RECOURSE_PHONE_DRY_RUN=1` plus `python scripts/fake_polyai.py`.

- **Live call on stage:** set `RECOURSE_VOICE_PARTY=supplier:halvard` (or `channel: polyai_voice` in `data/parties.yaml`). The agent speaks through the laptop and the judge playing the supplier answers into the mic. Use a headset to avoid echo.
- If the key was made in a regional Studio, set `POLY_REALTIME_URL` to that region's host. `scripts/check_polyai.py` tries the common hosts.
- Every call opens with: this is an AI agent calling on behalf of Norvane Chemicals, and the call is recorded.
- Any channel that fails falls back to a simulated call, and the timeline says so.

## Layout

```
recourse/
  app.py           FastAPI: start case, SSE stream, decision endpoint, dashboard, /api/polyai/* for PolyAI's agents
  calls.py         phone calls in flight: brief, answers and end of call posted by PolyAI
  case_runner.py   trace, narrow, fan out, score, approve, claim, write back
  graph.py         TuringDB query library and fixture fallback
  narrowing.py     faulty-vs-good comparison, who to call and why
  goals.py         questions per party role
  channels/        simulated.py, polyai_realtime.py, polyai_voice.py, polyai_phone.py, base.py
  scoring.py       fault shares, confidence, evidence ids
  claims.py        claim and customer notices
  writeback.py     Agent, AgentAction, WorkItem writes
  slack_bot.py     /recourse trigger and approval buttons (Socket Mode)
  static/index.html
data/parties.yaml  demo contacts, personas, contract terms
data/fixtures/     saved graph results for the offline fallback
polyai/README.md   Agent Studio setup: inbound customer line and outbound caller
scripts/           run_case.py, check_polyai.py, snapshot_fixture.py, fake_polyai.py (rehearse phone calls)
```

## TuringDB notes

`round(x, 2)` and `LIMIT $param` are not supported in 3.1. Round and slice in Python.
