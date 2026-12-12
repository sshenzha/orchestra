# Recourse

Finds who in a supply chain caused a failure and gets the money back. Built at the Orchestra Hackathon, London, 12 December 2026.
Read `docs/functional-spec.md` for the pitch version (problem, impact, solution, five use cases), `docs/recourse-spec.md` for the full product spec and `CLAUDE.md` for the build brief.

## How a case runs

The engine works on any of the 175 complaints in the `petrochem_ops` graph, not one scripted case.

1. **Trace** (`recourse/graph.py`). From the complaint to the delivery, its lots, their raw materials and suppliers, the plant events behind them, the order, invoice, certificate and safety data sheet. Then the radius: everything else the same cause reached.
2. **Classify and narrow** (`recourse/narrowing.py`). Work out the kind of complaint (product quality, late, damaged, seal, short, certificate, SDS, invoice), then compare failed goods with good ones for each kind of party: raw lots against the same site's other lots and other sites; the haulier's record on this kind of complaint against its share of all deliveries; plant alarms, deviations and release results on the lots; delays traced to plant events and deferred maintenance. Only parties the graph cannot clear are called. Norvane's own teams get a work item, not a call.
3. **Contact in parallel** (`recourse/channels/`). Questions come from `recourse/goals.py` by role and kind of complaint. Parties without a hand-written persona get one built from the graph facts (`recourse/parties.py`).
4. **Score** (`recourse/scoring.py`). Fault share, confidence and evidence ids per party. "Unknown" is a valid share.
5. **Approve**. Anything under 0.85 confidence or over EUR 5,000 goes to a person, in Slack or on the dashboard.
6. **Claim and write back**. A claim against the outside party at fault, within its contract cap (no claim when the fault is Norvane's own), customer notices, and `Agent`, `AgentAction` and `WorkItem` nodes in one TuringDB change. Each internal team's work item is assigned to a person in that role.

What the planted stories give:

| Complaint | Kind | What the graph finds | Calls |
| --- | --- | --- | --- |
| CP-2602 to CP-2609 | Off-colour product | Raw ethylene from Halvard's Rafnes cracker failed acetylene tests while its other lots passed. 7 raw lots (9,760 t), 18 EO lots, 81 finished lots, 226 deliveries, 122 customers, 20 countries, EUR 14.07m | Supplier, haulier, top 2 customers |
| CP-2601 | Hazy DEG | Vacuum loss on column C-425, a deviation, and a lot shipped under concession after failing release | Haulier, top 2 customers; plant and release teams get work items |
| CP-2770 to CP-2775 | Two weeks late | Compressor K-210 tripped after its inspection was deferred; 51 orders delayed, EUR 575,000 in penalties | None: the records explain it |

## Run it

Needs [uv](https://docs.astral.sh/uv/). It installs Python 3.13 and every dependency from `uv.lock`.

```bash
uv sync

# TuringDB with the hackathon graphs, in a separate folder
git clone https://github.com/turing-db/orchestra-datasets ../orchestra-datasets
(cd ../orchestra-datasets && PATH="$PWD/../orchestra/.venv/bin:$PATH" ./start.sh)

cp .env.example .env                       # then fill it in
uv run scripts/check_polyai.py             # does the PolyAI key work?
uv run scripts/run_case.py --list          # every complaint, grouped by kind
uv run scripts/run_case.py CP-2601 --auto  # one case in the terminal
uv run uvicorn recourse.app:app --port 8000  # dashboard at http://localhost:8000, pick any complaint
uv run pytest                              # offline tests on the saved fixtures
```

Nothing is required except uv: with no TuringDB it serves the saved investigations in `data/fixtures/` (one or more of every kind of complaint; refresh with `uv run scripts/snapshot_fixture.py`), with no PolyAI key the calls are scripted, with no Anthropic key the parties use scripted answers that agree with the graph.

Claude calls can go through a proxy that speaks the Anthropic Messages API, such as LiteLLM: set `ANTHROPIC_BASE_URL`, the proxy's key in `ANTHROPIC_API_KEY` (or `ANTHROPIC_AUTH_TOKEN` for a Bearer token), and a model name the proxy serves in `ANTHROPIC_MODEL`.

## Voice: PolyAI

What the docs say, and what we use:

| Route | Status | Used for |
| --- | --- | --- |
| Dialog-RSN-1 realtime, `wss://api.studio.poly.ai/v1/realtime`, header `X-API-KEY` | Self-serve with the key | Our side of every call. Text mode for the simulated parties, audio mode for the live one |
| Agents API outbound calls, `POST /v1/agents/{id}/telephony/outbound-calls`, header `X-API-KEY` | PolyAI must enable outbound calling for the agent | `polyai_phone` channel: a judge's mobile rings |

- **Real phone calls (the planned demo):** a teammate phones the complaint in to a PolyAI number, and PolyAI rings each judge who plays a stakeholder. Setup, prompts and function code for Agent Studio are in `polyai/README.md`; role cards are in `docs/demo-roles.md`. Only parties listed in `RECOURSE_PHONES` get a real call, by sid (`supplier:halvard`) or by role (`supplier`, `carrier`, `customer`: the first party of that role in any case). Rehearse without PolyAI: `RECOURSE_PHONE_DRY_RUN=1` plus `uv run scripts/fake_polyai.py`.

- **Live call on stage:** set `RECOURSE_VOICE_PARTY=supplier:halvard`, or a role such as `supplier` for any case (or `channel: polyai_voice` in `data/parties.yaml`). The agent speaks through the laptop and the judge playing the supplier answers into the mic. Use a headset to avoid echo.
- If the key was made in a regional Studio, set `POLY_REALTIME_URL` to that region's host. `scripts/check_polyai.py` tries the common hosts.
- Every call opens with: this is an AI agent calling on behalf of Norvane Chemicals, and the call is recorded.
- Any channel that fails falls back to a simulated call, and the timeline says so.

## Layout

```
recourse/
  app.py           FastAPI: start case, SSE stream, decision endpoint, dashboard, /api/polyai/* for PolyAI's agents
  calls.py         phone calls in flight: brief, answers and end of call posted by PolyAI
  case_runner.py   trace, narrow, fan out, score, approve, claim, write back
  graph.py         TuringDB query library (one shared connection, cached), fixture fallback, Norvane's teams
  narrowing.py     kind of complaint, failed-vs-good comparison, who to call, who is cleared, and why
  goals.py         questions by role and kind of complaint, with scripted answers both ways
  parties.py       contract terms, personas from parties.yaml or from graph facts, phone and voice routing
  channels/        simulated.py, polyai_realtime.py, polyai_voice.py, polyai_phone.py, base.py
  scoring.py       fault shares, confidence, evidence ids
  claims.py        claim and customer notices
  writeback.py     Agent, AgentAction, WorkItem writes
  slack_bot.py     /recourse trigger and approval buttons (Socket Mode)
  static/index.html
data/parties.yaml  contract terms by role, hand-written personas for the rehearsed scenario
data/fixtures/     saved investigations and the complaint index, for the offline fallback
polyai/README.md   Agent Studio setup: inbound customer line and outbound caller
scripts/           run_case.py, check_polyai.py, snapshot_fixture.py, fake_polyai.py (rehearse phone calls)
tests/             offline tests on the fixtures
```

## TuringDB notes

`round(x, 2)` and `LIMIT $param` are not supported in 3.1, and `sum(DISTINCT x)` drops equal amounts. Round, slice and total in Python.

Each case writes two changes to the graph (the case, then the approval), and each adds about 75 MB on disk. Rehearse as often as you like, but run bulk tests with `RECOURSE_WRITEBACK=0`. To reset the graph: `./stop.sh` in the datasets repo, delete `.turing/graphs/petrochem_ops`, then `./start.sh` re-imports it in seconds.
