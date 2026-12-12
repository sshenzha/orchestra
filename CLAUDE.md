# Recourse: build brief

You are helping Rasal and Shihao build **Recourse** at the Orchestra Hackathon, London, Saturday 12 December 2026. Announcements are at 19:00. The demo must work live, so every choice favours a working demo over completeness.

Read `docs/recourse-spec.md` (full functional spec) and `docs/hackathon-context.md` (judging, sponsors, data) before suggesting architecture.

## The product in one paragraph

When goods fail (a complaint, a return, a damaged delivery, a contaminated batch), Recourse traces the chain of custody in a graph and narrows down who could be at fault by comparing the failed goods with good ones. It then calls only the parties the graph cannot rule out, in parallel, scores who is at fault with a confidence score and evidence, asks a human to approve anything uncertain, files the recovery claim against the party at fault and writes the whole case back to the graph as an audit trail.

The rule: graph first, phone second. Never call everyone. Every party the agent does not call is listed with the evidence that cleared it.

Pitch line: "A £10 return was never worth a phone call. Grouped by cause, 4,000 of them are a £40,000 claim. Our agent checks the records first and only calls the parties it cannot rule out."

## What we demo (one scenario, done well)

**Contaminated ethylene at Norvane Chemicals**, from the TuringDB `petrochem_ops` dataset.

In May 2026 a converter upset at the Halvard Rafnes cracker (tier-2 site behind supplier Halvard Olefins) put acetylene into ethylene delivered to the Teesmouth plant. The graph already holds the answer:

- Trigger: complaint `CP-2602`, Brennmoor PET, "Yellowish colour in received product", delivery `DL-809080` by Ferrovia Chem Rail
- 7 contaminated `RawMaterialLot`s, about 9,760 tonnes, received 6 to 19 May, all failed the incoming acetylene test
- 18 ethylene oxide lots and 81 finished lots made from them (not 98: checked in the graph), 226 shipments, 122 customers, 20 countries, about EUR 14.07m invoiced
- 5 hauliers carried those shipments
- Fault lies upstream with the supplier. Norvane has a small share: its incoming QC let failed ethylene into production

What the graph clears before any call (these are the numbers the dashboard shows):

- Same cracker, same weeks: 51 lots passed at about 0.8 ppm acetylene, the 7 suspect lots failed at 6.4 ppm on average. The other two crackers passed every test.
- 7 colour complaints traced to these lots came through 5 different hauliers, so transport is not the shared cause.
- No plant alarm is linked to the complaint lots.

Demo flow, about 3 minutes:

1. **Trigger.** A customer complaint about off-colour MEG arrives. Either a judge phones in, or someone types it into Slack (`/recourse` or a mention). A dashboard button is the fallback.
2. **Trace.** The dashboard shows the graph walk live: complaint, shipment, finished lot, ethylene oxide lot, contaminated raw lot, supplier site, supplier. Then the forward radius: how many other lots, shipments, customers and countries.
3. **Narrow.** The suspects panel shows each party's likelihood from the graph alone, the evidence, and a decision: call for cause, call for containment, internal ticket, or cleared. It says who will not be called: 4 other hauliers and 120 other customers.
4. **Ask only the parties left, at once.** Parallel conversations with: the supplier (Halvard Olefins), the complaint's haulier (Ferrovia Chem Rail, to rule out a dirty tank car and find loads in transit), and the 2 customers with the most affected lots (Elvaston Cosmetics, Pellar Home Care) for containment. Norvane's incoming QC gets a work item, not a call. One conversation is live: PolyAI speaks through the laptop and a judge plays Halvard's quality manager. The others are simulated but look the same on screen.
5. **Score.** Fault shares with confidence and evidence appear per party: Halvard Olefins 90% (confidence 0.92), Norvane incoming QC 10% (0.61), Ferrovia Chem Rail 0% (0.88).
6. **Human in the loop.** The low-confidence internal share and the claim (above EUR 5,000) go to Slack with Approve / Reject buttons, and to the dashboard. The approver taps Approve.
7. **Act and record.** The agent drafts the recovery claim against Halvard Olefins (ethylene price plus customer remedies, capped at the EUR 2m liability limit, EUR 6.9m above the cap referred to the insurer; evidence list, contract basis, deadline), drafts customer notices, and writes `Agent`, `AgentAction` and `WorkItem` nodes back to TuringDB in one change. Approval updates them in a second small change. The dashboard shows the audit trail.

Stretch only if the core works by 17:30: run the same engine on the `global_shipping` reefer failure (EUR 1,733,733 cargo claim, shared fault between carrier and controller maker) to prove it works across industries.

## Architecture

Three layers. Build them in this order; the orchestration layer does not change if the scenario changes.

1. **Graph layer: TuringDB.** Source of truth for the chain of custody, and the audit trail.
2. **Orchestration layer.** One case runner that: loads the case, runs trace queries, narrows the suspects (failed goods against good goods), decides which parties to contact and which are cleared, fans out conversations in parallel to the shortlist only, collects structured answers, scores fault, routes to approval, files the claim, writes back. The orchestrator does the reasoning; PolyAI is the voice, not the brain.
3. **Human-in-the-loop layer.** Slack app for triggers and approvals, plus a web dashboard that shows the case live.

### Suggested stack (change if a teammate has a strong reason)

- Python 3.12, FastAPI, `asyncio` for the parallel fan-out
- `turingdb` Python SDK (Cypher over the local server)
- Anthropic SDK with tool use for reasoning: choosing parties, writing call goals, extracting structured answers, scoring, drafting the claim
- PolyAI for voice (see below)
- Slack Bolt for Python in Socket Mode (no public URL needed for Slack)
- Dashboard: one page served by FastAPI, updated by Server-Sent Events. Keep it plain HTML and JS unless a framework is already set up.
- Modal only to deploy at the end if there is time; run locally for the demo

### Voice: PolyAI, with a safe fallback

PolyAI's advice at the kickoff: build with an open-source agent framework plus their speech-to-speech model, because their hosted platform can only call a few external APIs (Slack, Resend, Airtable, Notion, Stripe). Their engineer Sammy can enable other hosts. Do not request UK numbers (approval takes days). Stay off VPN when signing up.

We follow that advice: our own orchestrator does the reasoning, and PolyAI's speech-to-speech model, Dialog-RSN-1, runs our side of each conversation. What the docs (docs.poly.ai) say, and how the code uses it:

| PolyAI route | Access | Used for |
| --- | --- | --- |
| Dialog-RSN-1 realtime: WebSocket `wss://api.studio.poly.ai/v1/realtime`, key in header `X-API-KEY`, env `POLY_API_KEY`. OpenAI Realtime style events: `session.update` (instructions, tools, `output_modalities`), `conversation.item.create`, `response.create`, tool calls via `response.function_call_arguments.done` | Self-serve with our key. Regional keys need that region's host (`POLY_REALTIME_URL`) | Text mode: our agent in every simulated conversation. Audio mode (PCM16, 16 kHz in, 24 kHz out): the live call through the laptop mic |
| Outbound Calling API: `POST /v1/outbound-calling` with `to_number` and `metadata`, header `X-PolyAi-Auth-Token`, then poll `/v1/outbound-calling/{call_sid}/status` | Not self-serve: PolyAI must enable it and issue the token. Returns status only, not answers | Real phone calls, off by default. Ask Sammy before relying on it |

The agent asks its questions one at a time and calls two tools we declare: `record_answer(question_id, answer, confirms, evidence_offered)` and `end_call(summary)`. All calling sits behind one interface so the demo never depends on it:

```python
class PartyChannel(Protocol):
    async def contact(self, party: Party, goal: CallGoal, emit: Emit) -> PartyResponse: ...
```

Channels in `recourse/channels/`: `SimulatedChannel` (PolyAI as our agent in text mode; the party is Claude playing the persona, or the scripted answers in `parties.yaml` with no Anthropic key), `PolyVoiceChannel` (live, laptop mic and speaker, use a headset), `PolyPhoneChannel` (outbound API). Pick per party in `parties.yaml`, or set `RECOURSE_VOICE_PARTY=supplier:halvard` (or a role such as `supplier`, for any case) to make that party the live call. `RECOURSE_PHONES` takes sids or roles the same way. Any channel that fails falls back to `SimulatedChannel`, and the timeline shows the switch. Run `uv run scripts/check_polyai.py` to test the key.

Every real call must open with: this is an AI agent calling on behalf of Norvane Chemicals, and the call is recorded.

## Data model (our own, on top of the graph)

The dataset has no phone numbers and no supplier contract terms. Add a small overlay file, `data/parties.yaml`, that maps graph nodes to demo contacts and terms:

```yaml
- sid: supplier:halvard            # the real sid from the graph
  role: supplier
  name: Halvard Olefins
  channel: simulated               # simulated | polyai_voice | polyai_phone
  phone: "+44..."                  # only for polyai_phone
  persona: "Ingrid Solheim, quality manager. Confirms the May converter upset when asked directly..."
  scripted_answers: { incident: "Yes. We had an acetylene converter upset...", lab_data: "..." }
  contract: { claim_window_days: 60, liability_cap_eur: 2000000, basis: "Supply agreement clause 9, conformity to spec" }
```

The file holds the four demo parties: `supplier:halvard`, `carrier:2` (Ferrovia Chem Rail), `customer:c9` (Elvaston Cosmetics), `customer:c287` (Pellar Home Care), plus the internal party, which gets a ticket.

Core objects in code (`recourse/models.py`):

- `Case`: id, trigger text, source record, status, timeline of events
- `Suspect`: party, role, prior likelihood from the graph alone, evidence, decision (contact, contain, ticket, cleared), reason
- `Party`: sid, role (supplier, carrier, customer, insurer, internal), channel, persona, scripted answers, contract terms
- `CallGoal`: the questions to ask and the evidence wanted, generated per party
- `PartyResponse`: structured answers, evidence items, transcript, sentiment, timestamps
- `FaultScore`: party, share (0 to 1, all shares sum to 1 including "unknown"), confidence (0 to 1), evidence ids, rationale in plain words
- `Claim`: counterparty, amount, currency, basis, evidence list, deadline, status

Approval rule: auto-approve when confidence is at least 0.85 and amount under EUR 5,000; otherwise send to Slack. Any share above zero with confidence under 0.85 also goes to a person. In the demo the supplier claim is large and the internal share is low-confidence, so both go to Slack.

## Narrowing (graph first, phone second)

`recourse/narrowing.py` turns the graph results into a ranked list of suspects before any call. The method is to compare failed goods with good goods and find what only the failed ones share:

- **Supplier:** incoming results for the suspect raw lots against the same site's other lots in the same weeks, and against other suppliers of the same material. Recorded incidents at the site add weight.
- **Hauliers:** do the complaints about the same fault concentrate on one carrier? If not, the haulier gets a low prior, and only the complaint's own haulier is called, to rule out contamination and find loads in transit.
- **Own plant:** alarms on the affected lots, and failed raw material that was still used (a control gap). Internal teams get a `WorkItem`, never a call.
- **Customers:** many customers with the same fault rules out misuse. The top 2 by affected lots get a containment call; the rest get written notices.

Only parties marked `contact` or `contain` are called. The dashboard lists everyone else with the evidence that cleared them.

## Key Cypher

Recall radius (from `orchestra-datasets/datasets/petrochem_ops/queries.cypher`, query 4):

```cypher
MATCH (up:SupplierSite {incident: "Acetylene converter upset, May 2026"})<-[:SHIPPED_FROM]-(r:RawMaterialLot {contaminated: true})
      <-[:CONSUMED]-(eo:IntermediateLot)<-[:CONSUMED]-(l:Lot)<-[:CARRIES_LOT]-(sh:Shipment)-[:FULFILS]->(:OrderLine)
      <-[:HAS_LINE]-(:SalesOrder)-[:PLACED_BY]->(c:Customer)-[:IN_COUNTRY]->(co:Country)
RETURN c.name AS customer, co.name AS country, count(DISTINCT l) AS lots, count(DISTINCT sh) AS shipments
ORDER BY lots DESC, customer LIMIT 25;
```

Carriers on those shipments: `(sh:Shipment)-[:BY_CARRIER]->(:Carrier)`. Invoice value: `(:Invoice)-[:BILLS]->(sh)`. Supplier: `(r)-[:DELIVERED_UNDER]->(:PurchaseOrder)-[:FROM_SUPPLIER]->(:Supplier)`. Lab evidence: `(r)-[:HAS_RESULT]->(:LabResult {kind: "incoming"})`.

Build a small query library (one Python function per question) rather than letting the model write free Cypher during the demo. The library is in `recourse/graph.py`; `investigate(code)` runs it all for any complaint and returns one dict (cached for 10 minutes; graph-wide baselines are cached too). If TuringDB is down, `FixtureGraph` serves the same dict from `data/fixtures/<code>.json`, with `complaints.json` as the index (refresh with `uv run scripts/snapshot_fixture.py`, which saves one or more of every kind of complaint).

TuringDB 3.1 gotchas found while building: `round(x, 2)` and `LIMIT $param` are not supported, so round and slice in Python. An unknown label or property returns 0 rows, not an error. `sum(DISTINCT x)` drops equal amounts. Every change is stored as a new version on disk (about 75 MB here), and after a few hundred changes lookups by property slow from under 1 ms to 30 ms: run sweeps with `RECOURSE_WRITEBACK=0`. To reset the graph, stop TuringDB, delete `.turing/graphs/petrochem_ops` in the datasets repo and run `./start.sh`, which re-imports it in seconds.

## Writing back to TuringDB

Follow `orchestra-datasets/docs/building-agents.md`:

- Register the agent once: `(:Agent {sid, code: "recourse", name, purpose, autonomy: "propose"})`
- One change per case run, one `CHANGE SUBMIT` at the end. Create each node with its edges in a single `MATCH ... CREATE` statement.
- Per decision: `(:AgentAction {sid, name, kind, summary, outcome, at, confidence, review_status: "pending_review"})` with `TAKEN_BY`, `ON`, `CITES`
- For human decisions: an open `(:WorkItem)` assigned to an employee in the supervising role
- When Slack approval comes back, set `review_status: "approved"` in a second small change

## Setup

```bash
uv sync                                   # Python 3.13 and every dependency, from uv.lock
git clone https://github.com/turing-db/orchestra-datasets ../orchestra-datasets && (cd ../orchestra-datasets && ./start.sh)
# graph explorer: http://localhost:8080
uv run scripts/check_polyai.py            # PolyAI key works?
uv run scripts/run_case.py --list         # every complaint, grouped by kind
uv run scripts/run_case.py CP-2602        # one case in the terminal
uv run uvicorn recourse.app:app --port 8000   # dashboard at http://localhost:8000
uv run pytest                             # offline tests on the fixtures
```

`start.sh` needs the `turingdb` CLI on PATH; put `.venv/bin` first after `uv sync`.

Needs macOS 15+ on Apple silicon or Linux; otherwise `docker compose up -d`. Keep the datasets repo outside this repo or gitignore it.

Environment variables (never commit them; see `.env.example`): `POLY_API_KEY`, `POLY_REALTIME_URL`, `RECOURSE_VOICE_PARTY`, `POLYAI_OUTBOUND_TOKEN`, `POLYAI_OUTBOUND_HOST`, `ANTHROPIC_API_KEY`, `ANTHROPIC_MODEL`, `ANTHROPIC_BASE_URL` and `ANTHROPIC_AUTH_TOKEN` (a proxy such as LiteLLM), `POLY_AGENT_ID`, `POLY_ENVIRONMENT`, `POLY_AGENTS_API_KEY`, `RECOURSE_PHONES`, `RECOURSE_DEFAULT_COMPLAINT`, `RECOURSE_WRITEBACK`, `RECOURSE_WEBHOOK_KEY`, `PHONE_CALL_TIMEOUT_S`, `RECOURSE_PHONE_DRY_RUN` (real phone calls, see `polyai/README.md`), `SLACK_BOT_TOKEN`, `SLACK_APP_TOKEN`, `SLACK_CHANNEL_ID`, `TURINGDB_HOST`, `TURINGDB_PORT`. `.env` is gitignored.

## Repo layout (built)

```
recourse/
  app.py            FastAPI: start case, SSE stream, case list (/api/cases), decision and approver notes, serves dashboard, /api/polyai/* webhooks
  calls.py          phone calls in flight; PolyAI's hosted agent fetches its brief and posts answers here
  case_runner.py    orchestration: trace, narrow, fan out, score, approve, claim, write back
  graph.py          TuringDB query library for any complaint, caches, fixture fallback, Norvane's teams
  narrowing.py      kind of complaint; failed-vs-good comparison; who to call, who is cleared, and why
  goals.py          questions by role and kind of complaint (fixed ids so answers can be scored)
  parties.py        contract terms, personas (parties.yaml or built from graph facts), phone and voice routing
  channels/         base.py, simulated.py, polyai_realtime.py, polyai_voice.py, polyai_phone.py, twilio.py (real calls via the bridge)
  scoring.py        fault shares, confidence, evidence ids
  followups.py      after the calls: the decision from what the providers said, follow-up tasks for named teams
  claims.py         claim and customer notices
  writeback.py      Agent, AgentAction, WorkItem writes
  slack_bot.py      /recourse trigger and approval buttons
  llm.py, models.py, events.py, config.py
  static/index.html dashboard: Cases list, Tasks (approvals per person), and a live TuringDB graph per case
data/parties.yaml   contract terms by role, hand-written personas for the CP-2602 parties
data/fixtures/      saved investigations and complaints.json, for the offline fallback
polyai/README.md    Agent Studio setup for the live demo: inbound customer line, outbound caller to judges
scripts/            run_case.py, check_polyai.py, snapshot_fixture.py, fake_polyai.py, twilio_bridge.py, fake_twilio.py
tests/              offline tests on the fixtures (uv run pytest)
docs/               demo-roles.md has the judges' role cards
```

## Status

Works and tested against the live graph: trace, narrowing, parallel conversations (scripted), scoring, claim, write-back and review, dashboard over SSE, fixture fallback. The engine runs on every one of the 175 complaints (late, damaged, seal, short, certificate, SDS, invoice, quality), not only CP-2602; the dashboard has a picker. Dry-run phone flow rehearsed with `scripts/fake_polyai.py`. Not yet tested live: the PolyAI conversations (the key could not be reached from the build sandbox), the laptop voice call, Slack, and Claude-played parties (needs `ANTHROPIC_API_KEY`).

## Timeline (today)

| By | Done |
| --- | --- |
| 16:00 | TuringDB running, recall radius query returns 122 customers; repo skeleton; `.env` set |
| 16:45 | Case runner end to end with `SimulatedChannel` for every party, printing to the console |
| 17:15 | Dashboard streaming the case live; Slack trigger and approval working |
| 17:45 | One real PolyAI call in the fan-out; write-back to TuringDB |
| 18:15 | Rehearse the 3-minute demo twice; record a backup video of a full run |
| 18:30 | Freeze. Only fix bugs. |

Split: Rasal owns voice (PolyAI), the Slack app and the case runner. Shihao owns the graph queries, scoring, write-back and the dashboard. Change this if the team agrees otherwise.

## Design rules for the dashboard (judged by VASA: clarity, trust, specificity, craft, works live)

- One screen tells the story: left, the case timeline; centre, the graph trace, the suspects (who is called and who is cleared) and the claim; right, the parties with live call status and their fault scores.
- One accent colour, one font, consistent spacing. No badges everywhere, no gradients, nothing that looks AI-generated.
- Every score and every suspect shows its evidence on click. Trust comes from showing why, including why a party was not called.
- Specific numbers on screen: 7 raw lots, 9,760 t, 18 EO lots, 81 finished lots, 226 deliveries, 122 customers, 20 countries, EUR 14.07m, the claim amount, the deadline.

## Rules for you, the coding agent

- Working demo first. Do not add features outside the demo flow unless the core works.
- Never let the demo depend on a network call that can fail without a fallback. Every external call needs a timeout and a simulated fallback.
- No secrets in git. No real customer data; this dataset is synthetic.
- Keep the fault decision explainable: every share needs evidence ids and a one-line rationale.
- Never claim a party is at fault without evidence; "unknown" is a valid share.
- Ask before large refactors. Prefer small, runnable steps and show how to run each one.
- Writing style for any user-facing text: plain, short sentences, no em dashes.

## Side prize

Originator pays for long agent coding sessions. Install their session capture tool and start it before this coding session begins. Both teammates can enter separately.
