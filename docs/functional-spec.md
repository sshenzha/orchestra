# Recourse: functional specification

Orchestra Hackathon, London, 12 December 2026 · Rasal and Shihao

This is the short version for the pitch. The full product spec is [recourse-spec.md](recourse-spec.md), and the build brief is [CLAUDE.md](../CLAUDE.md).

**One line:** Recourse finds out who in a supply chain caused a failure and gets the money back from them. It checks the records first, then calls only the parties the records cannot rule out.

**Pitch line:** "A £10 return was never worth a phone call. Grouped by cause, 4,000 of them are a £40,000 claim. Our agent checks the records first and only calls the parties it cannot rule out."

---

## 1. Problem statement

When goods fail, the company closest to the customer pays, not the company that caused the failure.

A customer returns a cracked £10 phone case. The marketplace refunds them within a day. The crack could come from a weak factory batch, the wrong carton, a crushed pallet, a drop in the warehouse, a careless driver or the customer. Finding out means pulling records from five systems and phoning four or five companies, some abroad. That costs more than £10, so nobody asks. The refund is written off, and the party who caused it never pays and never fixes it.

The same thing happens at every layer of the chain:

| Who absorbs the loss today | Evidence of the gap |
| --- | --- |
| Retailers and marketplaces refund the customer | US returns were expected to reach $849.9 billion in 2025, and handling a return costs about 30% of the item's value ([NRF](https://nrf.com/media-center/press-releases/consumers-expected-to-return-nearly-850-billion-in-merchandise-in-2025), [Appriss via Repceipt](https://www.repceipt.com/reports/retail-returns-statistics)) |
| Manufacturers pay warranty and recover little from suppliers | The median manufacturer recovers 35% of the warranty cost its suppliers caused ([APQC via AgastyaAI](https://www.agastyaai.co/insights/the-median-oem-recovers-35-percent-of-the-warranty-cost-its-suppliers-caused)) |
| Shippers absorb freight damage | About half of eligible freight claims are never filed ([CorePiper](https://corepiper.com/blog/state-of-freight-claims-2026), vendor data) |
| Insurers pay claims and miss recovery | Missed subrogation is estimated at $15 billion a year ([NAIC](https://content.naic.org/sites/default/files/cipr-jir-2023-2.pdf)) |
| Suppliers lose retailer deductions | 60% to 70% of disputed chargebacks are written off ([Cleo via FreightWaves](https://www.freightwaves.com/news/cleo-otif-failures-cost-cpg-100-billion)) |

Where recovery does happen, it is done by averaging, not by cause. Amazon charges its first-party vendors a flat damage allowance, a percentage of everything it buys, so a careful vendor pays the same rate as a careless one. A carrier or warehouse that caused the damage pays nothing.

## 2. Why we are solving this

**Finding the cause costs more than the case is worth.** One quality manager put it this way: root cause takes about 4 hours, finding the data takes 4 days ([Timpia case study](https://www.timpia.ai/blog/manufacturing-quality-management-system-software-automotive-case-study)). In the sponsor's dataset, a complaint takes a median of about 8 days from logging to an agreed remedy. Most of that time goes on chasing records and people, not on thinking.

**The parties are outside the company.** Suppliers abroad often do not answer email. Carriers, warehouses and insurers each hold part of the evidence. Nobody holds the whole chain.

**Deadlines are short.** Amazon now gives sellers about 60 days for most FBA reimbursement claims, and has paid them at manufacturing cost rather than selling price since 31 March 2025. Supply contracts and carriers have their own windows. Slow investigations miss them.

**Three things have just changed, so this is now possible:**

1. Voice agents can hold a real business call and fill in structured answers reliably.
2. Graph databases can follow a 7 to 9 hop chain of custody in seconds.
3. The cost of one investigation has fallen to cents when the records do the work, and a few pounds when a call is needed. Grouping thousands of small failures by cause makes even a £10 return worth pursuing.

## 3. Impact

**For the company that absorbs the loss**

- **Money back.** Claims are filed against the party at fault, inside the contract window, with evidence the other side can check.
- **Small cases count.** Grouped by shared cause, 4,000 cracked £10 cases from one lot become one £40,000 claim.
- **Days become minutes.** The same trace and outreach that takes about 8 days in the dataset runs in a few minutes.
- **Fewer calls, not more.** The graph clears most parties before anyone is phoned. In our demo, 5 hauliers and 122 customers come down to 4 calls.

**For the supply chain**

- **Fairness.** Fault is shared by evidence, not by a flat allowance. A careful supplier stops paying for a careless carrier.
- **Prevention.** When the cause is a lot, a site or a lane, the agent can warn about the next delivery before it fails, and every supplier and carrier gets a scorecard.
- **The accused party can check the evidence.** Every claim lists what it rests on, which cuts down disputes.

**Illustrative economics** (assumptions, not forecasts, from [recourse-spec.md](recourse-spec.md)):

| Customer | Assumption | Recovered per year | Recourse revenue at a 20% share |
| --- | --- | --- | --- |
| Marketplace | 100,000 returns a day at £10; 10% have an upstream party at fault; half recovered | £18.25 million | £3.65 million |
| Manufacturer | $50 million of supplier-caused warranty cost; recovery raised from 35% to 60% | $12.5 million more | $2.5 million |

Recourse is paid from money it recovers: a share of cash recovered, a platform fee plus a lower share for large firms, or a fee per investigation for insurers and claims teams.

## 4. The solution

Recourse is an AI agent that runs the whole investigation, from the failure to the claim, and hands a person the one decision that matters.

**How a case runs: graph first, phone second.**

1. **Failure arrives.** A return, complaint, damaged delivery, failed lab test, warranty claim or paid insurance claim, from a returns feed, ERP, email, Slack or a phone call.
2. **Group by cause.** Failures that share a lot, supplier, lane, carrier, warehouse or time window become one case. The agent pursues the group, not the parcel.
3. **Trace the chain.** The agent follows the goods through the graph: raw material, lots, plant, shipment, carrier, warehouse, customer, and the contract that governs each hand-off.
4. **Narrow the suspects.** The agent compares the failed goods with good goods from the same chain. Whatever only the failed goods share is the suspect. Each party gets a likelihood from the records alone and one decision: call to find the cause, call for containment, internal ticket, or cleared.
5. **Ask only the parties left.** The agent calls the shortlist in parallel, in their language, and asks each for specific evidence. Every call opens by saying it is an AI agent and the call is recorded. Internal teams get a work item, not a call.
6. **Score the fault.** Each party gets a share of fault and a confidence score, with the evidence behind it. Shared fault and "unknown" are allowed.
7. **A person approves** anything uncertain or large, in Slack or on the dashboard, with one click.
8. **File and track.** The agent drafts the claim within the contract cap and window, and the notices to affected customers.
9. **Learn.** Every decision is written back to the graph as an audit trail, so the next similar failure is faster and every party gets a scorecard.

**What the agent never does**

- It never claims a party is at fault without evidence.
- It never moves money; a person or the company's own approval flow does.
- It never calls a party the records have already cleared.
- It never shares one customer's data with another party.

## 5. How we are building it

```mermaid
flowchart LR
  T[Trigger: dashboard, Slack or call] --> O[Orchestrator: case runner]
  O <--> G[(TuringDB graph)]
  O --> N[Narrowing: failed vs good]
  N --> C{Contact shortlist in parallel}
  C --> V[PolyAI Dialog-RSN-1: live voice]
  C --> S[PolyAI text + simulated party]
  C --> W[Internal work item]
  V --> SC[Scoring with evidence]
  S --> SC
  W --> SC
  SC --> A[Approval: Slack or dashboard]
  A --> CL[Claim and notices]
  CL --> G
```

| Layer | What it does | Built with |
| --- | --- | --- |
| Graph | Chain of custody, the narrowing evidence, and the audit trail | TuringDB, `petrochem_ops` dataset, a fixed query library in `recourse/graph.py` |
| Orchestration | Trace, narrow, fan out, score, approve, claim, write back | Python, FastAPI, asyncio (`recourse/case_runner.py`) |
| Voice | Our side of every conversation; a live spoken call through the laptop | PolyAI Dialog-RSN-1 realtime API (WebSocket), with `record_answer` and `end_call` tools |
| Reasoning | Plays the other parties in rehearsal, reads transcripts into structured answers | Anthropic Claude, with scripted fallbacks |
| People | Start a case, approve or reject | Slack app (Socket Mode) and a one-page dashboard over Server-Sent Events |
| Audit | Every decision as an `AgentAction`, the approval as a `WorkItem` | TuringDB write-back, one change per case |

**How we keep it trustworthy**

- **Explainable by design.** Fault scores are rules over evidence, not a black box. Every share lists its evidence ids and one plain sentence of reasoning.
- **Human gate.** Anything under 0.85 confidence or over EUR 5,000 goes to a person.
- **No single point of failure on stage.** If TuringDB is down, a saved copy of the graph results is used. If a PolyAI call fails, the case continues with a simulated call, and the timeline says so.
- **Compliance.** AI disclosure and recording notice open every call (the EU AI Act transparency duty applies from 2 August 2026). Contacts come only from records on file.

**Status today.** The full case runs end to end on the live graph: trace, narrowing, four parallel conversations, scoring, a capped claim, write-back and approval, on the dashboard and in the terminal. Real phone calls need PolyAI to enable outbound calling; until then the live call runs through the laptop.

## 6. Five use cases for the pitch

Each scenario follows the same engine: group, trace, narrow, call only who is left, score, approve, claim. Scenarios 2, 3 and 4 run on TuringDB data today. Scenarios 1 and 5 need generated data.

### Use case 1: Marketplace returns (the scale story)

- **Who pays today:** the marketplace refunds; the brand pays a flat damage allowance whatever the cause.
- **Trigger:** 4,000 returns of one kettle in six weeks, reason "arrived damaged". Each one is worth £25 or less, so none is ever investigated.
- **What the graph narrows:** 80% of the damaged units went through one fulfilment centre and one inbound carrier lane. The same factory lot shipped through other lanes arrived fine, so the factory is cleared and not called. A cluster of accounts with repeat returns is flagged as likely abuse, with no upstream claim.
- **Who gets contacted:** only the carrier on that lane, for its handling records. The fulfilment centre gets an internal ticket.
- **Outcome:** one claim of about £80,000 (3,200 grouped returns at £25) against the carrier. The brand stops paying the damage allowance for that lane.
- **Pitch line:** "No one calls about a £25 kettle. Recourse calls once about 3,200 of them."

### Use case 2: Contaminated raw material (the live demo)

- **Who pays today:** the manufacturer, Norvane Chemicals, compensates its customers.
- **Trigger:** complaint CP-2602 from Brennmoor PET: "Yellowish colour in received product".
- **What the graph narrows:** the complaint traces to 7 ethylene lots from one supplier site that failed the incoming acetylene test (6.4 ppm on average). The same site's other 51 lots passed at about 0.8 ppm, and two other suppliers passed every test. 7 complaints about the same fault came through 5 different hauliers, so transport is not the cause. No plant alarm touched the lots.
- **Who gets contacted:** the supplier (Halvard Olefins), the complaint's haulier to rule out a dirty tank car, and the two most exposed customers for containment. Not called: 4 other hauliers and 120 other customers, who get written notices. Norvane's own quality team gets a ticket, because the failed ethylene was still used.
- **Outcome:** supplier 90% at fault (confidence 0.92), Norvane quality control 10% (0.61), haulier 0% (0.88). A EUR 2 million claim at the contract's liability cap, with EUR 6.9 million above the cap referred to the insurer. Recall radius: 81 finished lots, 226 deliveries, 122 customers, 20 countries, EUR 14.07 million invoiced.
- **Pitch line:** "Eight days of phone calls and spreadsheets, done in minutes, and the right company pays."

### Use case 3: Late deliveries and contract penalties

- **Who pays today:** the manufacturer pays on-time penalties to its customers and usually blames logistics.
- **Trigger:** orders delivered late under contracts with an on-time clause; penalties recorded on the orders (the K-210 compressor story in `petrochem_ops`).
- **What the graph narrows:** every delivery has timestamps, so the agent finds where the time was lost. Here, Teesmouth made no ethylene oxide based lots for six days. The trace leads to a compressor trip, and from there to a bearing inspection that was deferred twice without approval.
- **Who gets contacted:** first the haulier, because lateness looks like a transport problem. In the pitch, a judge plays the dispatcher and confirms the loads were not ready, which clears the haulier. The agent moves to the next suspect: the plant gets an internal ticket with the deferred work order attached.
- **Outcome:** no false claim against the haulier. The penalties are traced to an internal maintenance decision, with a corrective action, and the audit finding that flagged the same pattern before.
- **Pitch line:** "Recourse is not a blame machine. Sometimes the evidence points back at you, and it says so."

### Use case 4: Cold-chain failure and the insurance claim

- **Who pays today:** the cargo insurer pays out and rarely recovers.
- **Trigger:** a refrigerated container of vaccines from Aarhus to Singapore fails to end its defrost cycle. The cargo claim is EUR 1,733,733 (the reefer story in `global_shipping`).
- **What the graph narrows:** the controller model was named in the maker's bulletin, the carrier deferred the upgrade, and an audit finding says the bulletin was never applied. Eight failures of that controller version happened in the year.
- **Who gets contacted:** the insurer, the shipper and the controller maker, in parallel. The agent also finds four more containers with the same controller carrying cargo now.
- **Outcome:** fault shared between the carrier (deferred the fix) and the maker (the defect). The insurer gets a subrogation case, the carrier gets a recovery claim against the maker, and four live containers get a warning before they fail.
- **Pitch line:** "We do not just recover the last loss. We stop the next four."

### Use case 5: Warranty recovery from component suppliers (illustrative)

- **Who pays today:** the manufacturer (an automotive or electronics OEM) pays warranty claims. The median one recovers only 35% of what its suppliers caused.
- **Trigger:** a rise in warranty claims for one failure, for example a seized brake caliper across several car models.
- **What the graph narrows:** the failed parts share one component lot from one tier-2 supplier, while parts from other lots in the same models do not fail. Dealer workshops, assembly plants and carriers are cleared by the records.
- **Who gets contacted:** the tier-1 supplier and, through them, the tier-2 component maker, for test reports and the lot history. Dealers are not called.
- **Outcome:** a supplier recovery claim under the supply agreement, with the failure rate per lot as evidence, and an alert to quarantine the same lot in stock.
- **Pitch line:** "Moving warranty recovery from 35% to 60% is $12.5 million a year for a mid-size OEM."

## 7. What we need to learn next

- Do buyers trust an AI fault score enough to send a claim on it, and do they want to approve each claim or a batch?
- Which channel do suppliers and carriers answer fastest: call, email or portal?
- What share of marketplace returns has an upstream party at fault? Public figures are weak; a design partner's data is needed.
- Which first market after the hackathon: manufacturers (bigger cases) or 3PLs (more cases, faster sales)?

## Sources

- [NRF, 2025 returns](https://nrf.com/media-center/press-releases/consumers-expected-to-return-nearly-850-billion-in-merchandise-in-2025)
- [Repceipt, retail returns statistics](https://www.repceipt.com/reports/retail-returns-statistics)
- [AgastyaAI, APQC supplier warranty recovery median](https://www.agastyaai.co/insights/the-median-oem-recovers-35-percent-of-the-warranty-cost-its-suppliers-caused)
- [CorePiper, 2026 State of Freight Claims](https://corepiper.com/blog/state-of-freight-claims-2026)
- [NAIC, salvage and subrogation study](https://content.naic.org/sites/default/files/cipr-jir-2023-2.pdf)
- [FreightWaves, Cleo OTIF report](https://www.freightwaves.com/news/cleo-otif-failures-cost-cpg-100-billion)
- [Timpia, automotive 8D case study](https://www.timpia.ai/blog/manufacturing-quality-management-system-software-automotive-case-study)
- [Amazon, FBA reimbursement claim windows](https://supplychain.amazon.com/support/reimbursements)
- [SPS Commerce, Amazon reimbursement policy changes](https://www.spscommerce.com/community/articles/amazon-reimbursement-policy)
- [TuringDB orchestra-datasets](https://github.com/turing-db/orchestra-datasets) (synthetic data for use cases 2, 3 and 4)
- [PolyAI docs](https://docs.poly.ai) (Dialog-RSN-1 realtime and outbound calling)
