# Recourse: build brief

You are helping Rasal and Shihao build **Recourse** at the Orchestra Hackathon, London, Saturday 12 December 2026. Announcements are at 19:00. The demo must work live, so every choice favours a working demo over completeness.

Read `docs/recourse-spec.md` (full functional spec) and `docs/hackathon-context.md` (judging, sponsors, data) before suggesting architecture.

## The product in one paragraph

When goods fail (a complaint, a return, a damaged delivery, a contaminated batch), Recourse traces the chain of custody in a graph, contacts every party in the chain at the same time by phone and message, scores who is at fault with a confidence score and evidence, asks a human to approve anything uncertain, then files the recovery claim against the party at fault and writes the whole case back to the graph as an audit trail.

Pitch line: "A £10 return was never worth a phone call. Grouped by cause, 4,000 of them are a £40,000 claim, and our agent makes the calls."

## What we demo (one scenario, done well)

**Contaminated ethylene at Norvane Chemicals**, from the TuringDB `petrochem_ops` dataset.

In May 2026 a converter upset at the Halvard Rafnes cracker (tier-2 site behind supplier Halvard Olefins) put acetylene into ethylene delivered to the Teesmouth plant. The graph already holds the answer:

- 7 contaminated `RawMaterialLot`s (`contaminated: true`), about 9,760 tonnes
- 98 finished lots made from them, 226 shipments, 122 customers, 20 countries, about EUR 14.1m invoiced
- 5 hauliers carried those shipments
- Fault lies upstream with the supplier, not with Norvane

Demo flow, about 3 minutes:

1. **Trigger.** A customer complaint about off-colour MEG arrives. Either a judge phones in, or someone types it into Slack (`/recourse` or a mention). A dashboard button is the fallback.
2. **Trace.** The dashboard shows the graph walk live: complaint, shipment, finished lot, ethylene oxide lot, contaminated raw lot, supplier site, supplier. Then the forward radius: how many other lots, shipments, customers and countries.
3. **Ask every party at once.** The agent starts parallel conversations with: the supplier (Halvard Olefins), one haulier, and the top 2 affected customers. At least one is a real phone call to a teammate or judge playing that party. The others can be simulated but must look the same on screen.
4. **Score.** Fault shares with confidence and evidence appear per party. For example: supplier 90% (confidence 0.92), haulier 0% (0.88), Norvane process 10% (0.61).
5. **Human in the loop.** The low-confidence item goes to Slack with Approve / Edit / Reject buttons. The approver taps Approve.
6. **Act and record.** The agent drafts the recovery claim against Halvard Olefins (amount, evidence list, contract basis, deadline), drafts customer notices, and writes `Agent`, `AgentAction` and `WorkItem` nodes back to TuringDB in one change. The dashboard shows the audit trail.

Stretch only if the core works by 17:30: run the same engine on the `global_shipping` reefer failure (EUR 1,733,733 cargo claim, shared fault between carrier and controller maker) to prove it works across industries.

## Architecture

Three layers. Build them in this order; the orchestration layer does not change if the scenario changes.

1. **Graph layer: TuringDB.** Source of truth for the chain of custody, and the audit trail.
2. **Orchestration layer.** One case runner that: loads the case, runs trace queries, decides which parties to contact, fans out conversations in parallel, collects structured answers, scores fault, routes to approval, files the claim, writes back.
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

Do not guess PolyAI's API. Check their cheat sheet and docs, or ask Sammy, before writing the integration. Wrap all calling behind one interface so the demo never depends on it:

```python
class PartyChannel(Protocol):
    async def contact(self, party: Party, goal: CallGoal) -> PartyResponse: ...
```

Implement `PolyAIChannel` (real call) and `SimulatedChannel` (Claude plays the party from a persona, with a short delay and a streamed transcript). Pick per party in config, so one call is real and the rest are simulated.

Every real call must open with: this is an AI agent calling on behalf of Norvane Chemicals, and the call is recorded.

## Data model (our own, on top of the graph)

The dataset has no phone numbers and no supplier contract terms. Add a small overlay file, `data/parties.yaml`, that maps graph nodes to demo contacts and terms:

```yaml
- sid: supplier:halvard_olefins   # use the real sid from the graph
  role: supplier
  name: Halvard Olefins
  contact: { channel: polyai, phone: "+44..." }   # a teammate or judge
  persona: "Quality manager at Halvard Olefins. Confirms the May converter upset when asked for the incident record."
  contract: { claim_window_days: 60, liability_cap_eur: 2000000, basis: "Supply agreement clause 9, conformity to spec" }
```

Core objects in code:

- `Case`: id, trigger text, source record, status, timeline of events
- `Party`: sid, role (supplier, carrier, customer, insurer, internal), contact, persona, contract terms
- `CallGoal`: the questions to ask and the evidence wanted, generated per party
- `PartyResponse`: structured answers, evidence items, transcript, sentiment, timestamps
- `FaultScore`: party, share (0 to 1, all shares sum to 1 including "unknown"), confidence (0 to 1), evidence ids, rationale in plain words
- `Claim`: counterparty, amount, currency, basis, evidence list, deadline, status

Approval rule: auto-approve when confidence is at least 0.85 and amount under EUR 5,000; otherwise send to Slack. In the demo the supplier claim is large, so it always goes to Slack.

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

Build a small query library (one Python function per question) rather than letting the model write free Cypher during the demo. The model may still call a read-only `run_cypher` tool for follow-ups.

## Writing back to TuringDB

Follow `orchestra-datasets/docs/building-agents.md`:

- Register the agent once: `(:Agent {sid, code: "recourse", name, purpose, autonomy: "propose"})`
- One change per case run, one `CHANGE SUBMIT` at the end. Create each node with its edges in a single `MATCH ... CREATE` statement.
- Per decision: `(:AgentAction {sid, name, kind, summary, outcome, at, confidence, review_status: "pending_review"})` with `TAKEN_BY`, `ON`, `CITES`
- For human decisions: an open `(:WorkItem)` assigned to an employee in the supervising role
- When Slack approval comes back, set `review_status: "approved"` in a second small change

## Setup

```bash
pip install turingdb
git clone https://github.com/turing-db/orchestra-datasets && cd orchestra-datasets && ./start.sh
# graph explorer: http://localhost:8080
python scripts/queries.py petrochem_ops   # sanity check
```

Needs macOS 15+ on Apple silicon or Linux; otherwise `docker compose up -d`. Keep the datasets repo outside this repo or gitignore it.

Environment variables (never commit them): `ANTHROPIC_API_KEY`, `SLACK_BOT_TOKEN`, `SLACK_APP_TOKEN`, `SLACK_CHANNEL_ID`, PolyAI credentials, `TURINGDB_HOST`, `TURINGDB_PORT`. Keep a `.env.example`.

## Suggested repo layout

```
recourse/
  app.py            FastAPI: start case, SSE stream, approve endpoint, serves dashboard
  case_runner.py    orchestration: trace, fan out, score, approve, file, write back
  graph.py          TuringDB client and query library
  channels/         polyai.py, simulated.py, base.py
  scoring.py        fault shares and confidence
  claims.py         claim and notice drafting
  slack_bot.py      trigger and approval buttons
  writeback.py      Agent, AgentAction, WorkItem writes
  static/           dashboard
data/parties.yaml
docs/
```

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

- One screen tells the story: left, the case timeline; centre, the graph trace; right, the parties with live call status and their fault scores.
- One accent colour, one font, consistent spacing. No badges everywhere, no gradients, nothing that looks AI-generated.
- Every score shows its evidence on hover or click. Trust comes from showing why.
- Specific numbers on screen: 7 lots, 98 lots, 122 customers, EUR 14.1m, claim amount, deadline.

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
