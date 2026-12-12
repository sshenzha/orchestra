# Recourse: stakeholder pain points

Prepared for the Brox AI team, 12 December 2026 · Rasal and Shihao, Orchestra Hackathon, London

## Why we are sending this

We want Brox's market digital twin to tell us whether we are solving the right problems for the right people. This document lists every party involved when goods fail across company lines, the pain each one has today, and what Recourse proposes for each pain. Each pain is a hypothesis to test.

Please tell us, for each persona:

1. Is the pain real, and how sharp is it (would they pay, or would they just nod)?
2. Does our proposed answer fit, or does it create a new problem (trust, legal, relationships)?
3. Who would buy, who would block, and who would use it every day?

The questions we most want answered are in section 7.

---

## 1. What Recourse is

When something fails across company lines (a contaminated batch, a damaged or late delivery, a faulty return, a disputed invoice), the company nearest the customer usually pays, not the company that caused it. Finding the cause means pulling records from several systems and chasing four or five companies, often in other countries. That takes days to weeks, so small cases are written off and large ones settle late.

**Recourse is an AI agent that runs a company's own investigation and recovery workflow:**

1. **Trigger.** A complaint, return, damage report, failed lab test, warranty claim or paid insurance claim arrives from Slack, email, a phone call or a system feed.
2. **Load the workflow.** The agent loads the company's stored workflow for this kind of case: its steps, approvers and rules.
3. **Graph first.** The agent follows the chain of custody in a graph of the company's operations (lots, plants, shipments, carriers, warehouses, customers, contracts) and compares failed goods with good goods. Anything the records can clear is cleared, with the evidence.
4. **Ask only who is left, in parallel.** Outside parties get a voice call (PolyAI) or email in their language. Internal teams get a Slack message or a ticket. Every call says it is an AI agent and that it is recorded.
5. **Learn from history.** Past cases with each party shape who is asked first, how, and for what evidence.
6. **Score with evidence.** Each party gets a finding backed by evidence ids. "Unknown" is a valid answer.
7. **A person approves.** Anything uncertain, large, or going outside the company needs a named person's approval in Slack or on the dashboard.
8. **Act and record.** The agent drafts the claim, the supplier corrective-action request and the customer lot lists, then writes every step to an audit trail.

**Our wedge:** supplier quality and recovery for mid-size manufacturers, where cases are large and the buyer (VP Quality, with the CFO) already has a recovery target. The same engine runs freight claims, insurance recovery, retail deductions and returns.

**What the agent never does:** claim fault without evidence, move money, commit to credits, release or dispose of lots, contact regulators or the insurer on its own, call a party the records already cleared, or share one customer's data with another.

---

## 2. Evidence behind this document

| Source | What it tells us |
| --- | --- |
| **Five TuringDB company graphs** (chemicals, shipping, insurer, energy network, bank; synthetic, from the hackathon sponsor) | About 70 workflows are stored as steps with roles, procedures and deadlines. The slowest multi-party workflows: insurer fraud investigation 37 days median (67% of steps late), energy new connection 35 days, insurer claim first-notice-to-close 20 days across 5 departments (47% of steps late), insurer subrogation 18 days, bank complaint 14 days, chemicals complaint and corrective action 9 days. In every company the slowest steps are the ones that wait on another party. |
| **Web research** | Freight damage claims take about 65 days on average (Infios, vendor data). Retail deduction disputes take 41 days (HighRadius, vendor). Supplier corrective actions take 30 to 45 days (vendor). Insurance subrogation takes 160+ days to first recovery (Verisk), with about $15B a year missed (NAIC). Supplier onboarding takes 15 to 28 days for 63% of large firms (HICX). Invoice exceptions take 7+ days per error for the slowest firms (APQC). Security incidents take 241 days to find and contain (IBM). The median manufacturer recovers 35% of the warranty cost its suppliers caused (APQC). Once evidence is in, decisions are fast: Maersk aims to settle in 14 days after full documents. |
| **Expert reviews** (a four-time exit founder, a VC with a $1B fund, a 20-year VP Quality and supply chain practitioner) | The problem is real and large; lead with a money outcome, not "faster workflows". Contracts, liability caps, evidence standards and who may call whom decide whether this works in a real plant. |

Numbers marked "vendor" come from companies selling into the space. Numbers from the TuringDB graphs are synthetic and show the pattern, not market benchmarks.

---

## 3. The map of parties

```
UPSTREAM                   THE COMPANY THAT ABSORBS THE LOSS            DOWNSTREAM
Tier-2 producers  ─┐       Quality · Plant operations · Maintenance      ┌─ Distributors (home and abroad)
Raw material       ├──►    Procurement · Logistics · Warehouse      ──►  ├─ B2B customers
  suppliers        │       Customer service · Sales · Marketing          ├─ Retailers and marketplaces
Contract makers    │       Finance · Legal · Risk · Compliance · IT      └─ End consumers
Packers, labs     ─┘       Executives

ACROSS THE CHAIN: carriers (road, rail, sea, air) · freight forwarders · customs brokers · 3PLs ·
port terminals · last-mile couriers · insurers and brokers · banks and trade finance · regulators
```

Every company is both a customer and a supplier, so the same pains repeat at each layer. The accused party is also a potential user of Recourse.

---

## 4. Pain points inside the company that absorbs the loss

### 4.1 Quality and supplier quality (primary user)

| # | Pain point | What Recourse proposes |
| --- | --- | --- |
| Q1 | Root cause takes about 4 hours of thinking and about 4 days of finding data across the quality system (SAP QM or similar), the lab system, production records, the transport system and email. | Graph-first trace: the chain of custody and lab results come up in seconds, with the failed-versus-good comparison already done. |
| Q2 | Containment is a race: where did the suspect lots go, and has the customer used them yet? | Recall radius in seconds (in the demo: 81 finished lots, 226 deliveries, 122 customers, 20 countries). Lot-level quarantine lists per customer, drafted for account managers to send. |
| Q3 | Suppliers answer corrective-action requests (8D) late or with boilerplate; the 8D stalls at root cause. | The agent sends a specific evidence request (certificates, incident report, retained samples) by call and in writing, chases it, and pre-fills the 8D steps for the supplier to complete. |
| Q4 | Chasing the same three facts from five people one at a time. | Parallel outreach to only the parties the records cannot clear. |
| Q5 | Lots released under concession ("use it, we need the volume") come back to bite, and nobody links the complaint to the concession. | The graph links a complaint to concessions and failed incoming tests, and flags the company's own contribution openly. |
| Q6 | Recurring audit findings: the same failure pattern was flagged before and nobody connected it. | The agent surfaces past audit findings and past cases on the same site, lane or part. |
| Q7 | Deciding the recall scope alone, under time pressure, with incomplete data. | The radius plus an evidence pack the quality lead can defend; the decision stays with them. |
| Q8 | No evidence-backed supplier scorecard, so poor suppliers keep the same terms. | Every closed case is written back; each supplier and carrier gets a scorecard based on outcomes. |
| Q9 | Customer deadlines are missed: one plant took 26 days on complaints against a 14-day standard. | The workflow tracks each step against its deadline, and the dashboard shows what is waiting on whom. |
| Q10 | A verbal "yes, we had a problem" on the phone is worth nothing in a dispute. | Evidence is graded (system record, signed document, verbal). Verbal statements never decide anything; they trigger a document request. |
| Q11 | Quality is blamed when the root cause is upstream or in maintenance. | Shared and "unknown" findings are allowed. The agent points at the company itself when the evidence does (for example a deferred maintenance job). |

### 4.2 Plant operations and production

| # | Pain point | What Recourse proposes |
| --- | --- | --- |
| P1 | Lost production, flaring and rework from bad raw material, with no one recovering the cost. | The direct loss is calculated per case and included in the recovery claim where the contract allows it. |
| P2 | Plant alarms and process deviations are never linked to the lots that later fail. | The graph links alarms, deviations and lots; the agent checks them during narrowing. |
| P3 | Pressure to accept off-spec material to keep the line running. | Concession decisions are recorded with who signed them, so the next case can see the pattern. |
| P4 | Being pulled into investigations by email threads with no context. | Internal teams get one Slack message or ticket with the evidence attached and one clear question. |
| P5 | Late deliveries are blamed on logistics when the plant was the bottleneck. | The agent measures where time was lost on every delivery and says so, even when it is internal. |

### 4.3 Maintenance and reliability

| # | Pain point | What Recourse proposes |
| --- | --- | --- |
| M1 | Deferred maintenance is invisible until it causes a failure and contract penalties. | The graph links penalties and late orders to deferred work orders (the K-210 compressor case in the data). |
| M2 | Unapproved deferrals have no audit trail. | Each finding cites the work order, who deferred it, and whether it was approved. |
| M3 | Failure modes are recorded once and never reused. | Outcomes are written back, so the next case on the same equipment starts from the history. |

### 4.4 Procurement and sourcing

| # | Pain point | What Recourse proposes |
| --- | --- | --- |
| PR1 | Single-source suppliers: a claim can damage the relationship and the next price negotiation. | The agent never sends a claim on its own. Procurement sees the evidence pack and decides the tone and timing; the supplier's procurement owner is copied on contact. |
| PR2 | Liability caps and claim windows were negotiated years ago and nobody remembers them. | Contract terms (cap, window, notice period, exclusions) are attached to each supplier and checked on every case. |
| PR3 | No evidence-based supplier performance data for sourcing decisions. | Supplier scorecards built from closed cases: failure rate per lot, response time, accepted claims. |
| PR4 | A quality engineer or an agent calling a supplier around the account owner. | Approved contacts only: the supplier quality contact on file, with procurement copied. |
| PR5 | Supplier onboarding and certificate collection drag on for weeks (15 to 28 days for most large firms). | The same engine runs an onboarding workflow: it requests documents in parallel and chases them. (Later workflow, not the demo.) |

### 4.5 Logistics, transport and supply chain planning

| # | Pain point | What Recourse proposes |
| --- | --- | --- |
| L1 | Freight damage claims are filed late or not at all: about half of eligible claims are never filed (vendor data), and carriers have strict windows. | Claim windows are tracked per carrier, and the agent drafts the claim with the evidence before the window closes. |
| L2 | Proof of delivery, seal records and tank cleaning certificates are scattered across carriers' portals. | The agent requests the specific documents from the specific carrier on the shipment. |
| L3 | Lateness is assumed to be a transport problem by default. | Timestamps on every delivery show where the time was lost before anyone is called. |
| L4 | Disruptions (port strikes, blank sailings, reroutes) create document mismatches and penalties nobody traces back. | The graph links the disruption to affected shipments and to who carries the cost. (Shipping dataset scenarios.) |
| L5 | Calling five carriers to find which one carried the problem loads. | Narrowing: if failures came through several carriers, transport is cleared and no carrier is called. |
| L6 | Different liability regimes by mode and country (rail CIM, road CMR, sea Hague-Visby). | The claim draft uses the carrier's regime and limit, not full invoice value. |

### 4.6 Warehouse and fulfilment

| # | Pain point | What Recourse proposes |
| --- | --- | --- |
| W1 | The warehouse is blamed for damage that happened upstream. | Comparing damaged with undamaged units through the same site clears or implicates the warehouse with evidence. |
| W2 | Damage at receiving is not logged, so nobody can prove where it happened. | The agent asks for receiving logs and photos as specific evidence, and flags missing records. |
| W3 | Returns pile up with no root cause, just a reason code. | Returns are grouped by shared cause (lot, lane, site), and one case is opened per cause, not per parcel. |

### 4.7 Customer service and complaints

| # | Pain point | What Recourse proposes |
| --- | --- | --- |
| CS1 | A complaint comes in and the agent on the line has no idea what happened upstream. | The complaint is logged and traced while the customer is still on the call (the PolyAI customer line in the demo). |
| CS2 | Customers chase for updates and get "we are investigating". | The dashboard shows live status per case; the account manager gets a plain-language update to send. |
| CS3 | Complaint handling is slow: 13.8 days median in the bank dataset and about 8 days in the chemicals dataset (synthetic). | Parallel evidence gathering and a tracked workflow; target: first contact with every party in minutes, total cycle cut from weeks to days. |

### 4.8 Sales and account management

| # | Pain point | What Recourse proposes |
| --- | --- | --- |
| S1 | Learning about a quality problem from the customer, not from their own company. | Account managers are alerted as soon as their customers are in the recall radius. |
| S2 | Fear of an AI calling their customers. | The agent does not call customers. It prepares lot lists and a draft message; the account manager sends it. |
| S3 | Penalties and credits are agreed with customers before anyone knows the cause. | The cause and the responsible party are known before credit talks, so the cost can be passed upstream. |
| S4 | Losing accounts after repeated failures with no visible fix. | A corrective-action trail the account manager can show the customer. |

### 4.9 Marketing and brand

| # | Pain point | What Recourse proposes |
| --- | --- | --- |
| MK1 | Product reviews and brand reputation suffer for faults caused by a carrier or a supplier. | Attribution by cause stops the brand absorbing damage it did not cause, and gives facts for public responses. |
| MK2 | Recall communication is improvised. | The recall radius and lot lists feed a controlled communication plan; the agent does not publish anything. |

### 4.10 Finance: accounts payable, accounts receivable, controlling, CFO

| # | Pain point | What Recourse proposes |
| --- | --- | --- |
| F1 | Recoverable cost is written off: the median manufacturer recovers only 35% of supplier-caused warranty cost (APQC). | Claims filed with evidence, inside contract windows, against the party at fault. |
| F2 | Recovery is booked late, often as a credit note months later. | Each claim is tracked to cash or credit; finance sees the pipeline. |
| F3 | Reserves are set before the cause is known. | The evidence pack and likely outcome are available within hours, not weeks. |
| F4 | Penalties paid to customers are never traced back to who caused them. | Penalties are linked to the root cause and, where the contract allows, passed upstream. |
| F5 | Invoice exceptions (failed three-way match) wait 7+ days on requesters, receiving and suppliers. | The same engine chases the missing confirmation from each party in parallel. (Later workflow.) |
| F6 | Retailer deductions are written off: 60% to 70% of disputed chargebacks are never recovered (vendor data). | Dispute workflow with proof of delivery and evidence gathered automatically. (Later workflow.) |
| F7 | Small cases are below the threshold anyone will work on ($25 to $50 deductions are written off automatically). | Grouping by cause: 3,200 £25 returns become one £80,000 claim worth a person's time. |

### 4.11 Legal and contracts

| # | Pain point | What Recourse proposes |
| --- | --- | --- |
| LG1 | An AI-generated fault claim creates legal exposure. | No claim leaves without human approval. Findings are framed as evidence against contract elements, not percentages of blame. |
| LG2 | Consequential losses are usually excluded, but claims mix them with direct losses. | The claim splits direct loss from consequential loss and flags exclusions. |
| LG3 | Notice periods run from delivery or discovery, and a late notice kills the claim. | Windows are keyed to the right date and the contract clause. |
| LG4 | Recorded calls are discoverable and not privileged. | Calls gather facts only: no fault talk, no admissions asked for. Anything "in anticipation of a claim" goes through legal first. |
| LG5 | "You accepted the goods": a company that used failed material weakens its own claim. | The agent finds and states the company's own contribution up front, so legal is not surprised. |

### 4.12 Risk and insurance

| # | Pain point | What Recourse proposes |
| --- | --- | --- |
| R1 | Product recall cover requires notice at discovery; late notice voids cover. | The agent flags insurer notification as a required human step as soon as the recall radius passes a threshold. |
| R2 | Losses above the supplier's liability cap fall on the company. | The claim shows the amount above the cap (EUR 6.9 million in the demo) and routes it to the risk team. |
| R3 | No data on which suppliers and lanes carry the most risk. | Scorecards and case history per supplier, site and lane. |

### 4.13 Compliance, regulatory, health and safety

| # | Pain point | What Recourse proposes |
| --- | --- | --- |
| C1 | Regulated sectors (personal care, food, pharma, general product safety rules) have reporting duties with short windows. | The agent flags reporting duties and drafts the facts; a person decides and submits. It never contacts a regulator itself. |
| C2 | AI calls must disclose that they are AI (the EU AI Act transparency duty applies from 2 August 2026). | Every call opens with the AI disclosure and the recording notice. |
| C3 | Personal and customer data shared across parties. | One customer's data is never shared with another party; contacts come only from records on file. |

### 4.14 IT, data and operations systems

| # | Pain point | What Recourse proposes |
| --- | --- | --- |
| IT1 | Data sits in the ERP, quality system, lab system, production system and transport system, with no single view. | A graph that links the records across systems; the agent reads, and the system of record stays the source of truth. |
| IT2 | Another tool to integrate and secure. | Works through Slack and the existing quality system (create the quality notification and 8D record there); the graph is an index, not a replacement. |
| IT3 | AI agents acting without a trail. | Every action is written to an audit trail: what, why, evidence, who approved. |

### 4.15 Executives (COO, CEO)

| # | Pain point | What Recourse proposes |
| --- | --- | --- |
| E1 | The cost of poor quality is a known line item with no plan to recover it. | A recovery number per month, with the cases behind it. |
| E2 | No visibility of which partners cause the most loss. | Partner scorecards and loss by cause. |
| E3 | Fear of AI damaging key relationships. | Human approval on everything external; the agent narrows and drafts, people decide. |

---

## 5. Pain points of the outside parties

### 5.1 Raw material suppliers and tier-2 producers

| # | Pain point | What Recourse proposes |
| --- | --- | --- |
| SU1 | Hit with claims before seeing any data. | Every claim carries an evidence pack they can check, lot by lot. |
| SU2 | Their certificates of analysis are treated as worthless. | Certificates are logged as evidence and compared with incoming tests; matching certificates clear them. |
| SU3 | Blamed through tiers: the contract is with tier 1, the failure was at a tier-2 site. | The claim follows the contract chain; the tier-2 site is cited as evidence, not as the counterparty. |
| SU4 | Cold calls that go around their account owner. | Approved contacts only, with their procurement contact copied. |
| SU5 | One customer's claim eats the whole liability cap for the year. | Cap and existing claims are visible on both sides. |
| SU6 | Ambiguous specifications used against them. | The specification and test method are cited in the evidence pack. |
| SU7 | They do not get notified until weeks after the fact. | Early, specific questions, the same day the failure is seen. |
| SU8 | They want to contest with evidence, not phone calls. | Future: a supplier view to see and answer the evidence pack (the network effect: the accused party becomes a user). |

### 5.2 Contract manufacturers, packers, testing labs

| # | Pain point | What Recourse proposes |
| --- | --- | --- |
| CM1 | Packaging blamed for damage caused in transit, or the reverse. | Comparing damaged and undamaged units by packing batch and by lane separates the two. |
| CM2 | Lab results requested again and again in different formats. | One specific request, with the format needed. |
| CM3 | Small firms with no claims team. | Clear, short requests by phone or email in their language. |

### 5.3 Carriers: road, rail, sea, air

| # | Pain point | What Recourse proposes |
| --- | --- | --- |
| CA1 | Blamed by default for any damage or delay. | Carriers are cleared by evidence when failures cross several carriers, and are never called in that case. |
| CA2 | Claims arrive after the paperwork is gone. | Requests arrive within days, with the shipment, seal and document numbers. |
| CA3 | Unclear previous cargo or cleaning history. | The agent asks specifically for cleaning certificates and previous cargo. |
| CA4 | Shippers claim full value when the carrier's liability is limited by convention. | Claims use the carrier's limit under its regime. |
| CA5 | Dispatchers flooded with calls from many shippers. | Short, specific calls: three questions, under two minutes. |

### 5.4 Freight forwarders, customs brokers, port terminals

| # | Pain point | What Recourse proposes |
| --- | --- | --- |
| FF1 | Caught in the middle between shipper and carrier with no data. | Shipment-level evidence requests that name the right leg of the journey. |
| FF2 | Customs holds with an unknown root cause, and every stakeholder calls separately. | The customs hold workflow traces the cause and notifies only the affected parties. (Shipping dataset.) |
| FF3 | Sanctions and tariff changes affect cargo already in transit. | The graph finds exposed in-transit cargo and drafts the notices. (Shipping dataset.) |

### 5.5 Third-party logistics providers and last-mile couriers

| # | Pain point | What Recourse proposes |
| --- | --- | --- |
| TL1 | Chargebacks from clients without proof. | Evidence-based attribution clears them when the damage happened elsewhere. |
| TL2 | Missed delivery slots blamed on the driver when the cause was the warehouse cut-off. | Timestamps show where the delay started. |
| TL3 | They are also a buyer: they absorb carrier damage on behalf of clients. | The same engine files their claims against carriers. |

### 5.6 Distributors and wholesalers, at home and in other countries

| # | Pain point | What Recourse proposes |
| --- | --- | --- |
| D1 | Stuck between the customer's complaint and the manufacturer's slow answer. | Live case status and a lot list they can act on. |
| D2 | Different languages and time zones; emails in English go unanswered. | Calls and messages in their language, in their business hours. |
| D3 | Holding stock of suspect lots with no instruction. | Lot-level quarantine lists within hours. |
| D4 | Local regulations and product safety duties differ by country. | The agent flags country-specific duties for a person to act on. |
| D5 | Currency, Incoterms and who owns the goods when they failed. | The claim records the Incoterm and the point where risk passed. |

### 5.7 B2B customers (the companies that complain)

| # | Pain point | What Recourse proposes |
| --- | --- | --- |
| CU1 | Learning about bad material from their own quality control. | Proactive notice as soon as they are in the recall radius. |
| CU2 | Need lot-level quarantine lists within hours, not days. | Lists per customer, per delivery, drafted immediately. |
| CU3 | Their own regulatory duties (cosmetics, food contact). | Facts and lot data provided quickly so they can meet their own windows. |
| CU4 | Want credit commitments in writing from a person, not from a bot. | The agent never commits to credits; a person sends the commitment. |
| CU5 | Their complaint takes weeks and they hear nothing. | Live status and a named owner. |

### 5.8 Retailers and marketplaces

| # | Pain point | What Recourse proposes |
| --- | --- | --- |
| RM1 | Refund and forget: a £10 return is never worth investigating. | Grouping by cause makes small returns worth pursuing as one claim. |
| RM2 | A flat damage allowance charges careful and careless vendors the same. | Attribution by cause: the party at fault pays, careful vendors stop subsidising careless ones. |
| RM3 | About 9% of returns are estimated to be fraudulent (NRF). | Return patterns by account are flagged as likely abuse, with no upstream claim. |
| RM4 | Short claim windows with carriers and vendors. | Windows tracked per party. |

### 5.9 End consumers

| # | Pain point | What Recourse proposes |
| --- | --- | --- |
| EC1 | Repeated faulty products from the same brand. | Root causes get fixed because the party at fault pays and gets a scorecard. |
| EC2 | Slow refunds while the parties argue. | Refunds are not held up: the platform refunds, then Recourse recovers upstream. |

### 5.10 Insurers and brokers

| # | Pain point | What Recourse proposes |
| --- | --- | --- |
| IN1 | Subrogation is missed or slow: about $15 billion a year missed (NAIC), 160+ days to first recovery (Verisk). | The agent reviews paid claims for a third party at fault, gathers evidence and drafts the demand. |
| IN2 | Notice of a recall arrives late. | Early notice flagged to the insured's risk team. |
| IN3 | One in four property-liability insurers make no salvage or subrogation recovery at all (NAIC). | A low-cost recovery workflow that makes small recoveries worth doing. |

### 5.11 Banks and trade finance

| # | Pain point | What Recourse proposes |
| --- | --- | --- |
| B1 | Disputed invoices cannot be paid or financed; 29% of US firms name disputes as a cause of late payment (Atradius, cited via vendor). | Resolving the dispute with evidence unblocks payment. (Later workflow.) |
| B2 | Recovering scam payments from other banks is slow (the bank dataset's slowest step: 96 of 717 late). | Same engine: parallel requests to the receiving bank with the evidence. (Later workflow.) |

### 5.12 Regulators and authorities

| # | Pain point | What Recourse proposes |
| --- | --- | --- |
| RG1 | Late, incomplete incident reports. | Faster, evidence-backed facts for the company to report. The agent never contacts regulators. |
| RG2 | Recalls that miss affected lots. | Complete recall radius from the graph. |

---

## 6. Across borders

| Issue | Pain | What Recourse proposes |
| --- | --- | --- |
| Language | Suppliers and distributors abroad do not answer English email. | Calls and messages in the party's language. |
| Time zones | Calls land outside business hours and go unanswered. | Outreach scheduled in the party's business hours; retry, then switch channel. |
| Legal regimes | Different carrier conventions, contract law and limits by country. | The claim uses the right regime and limit per party. |
| Incoterms and ownership | Unclear where risk passed. | The Incoterm and handover point are recorded per shipment. |
| Data protection | Personal data across borders (GDPR). | Data minimisation; one party's data never goes to another. |
| AI rules | AI disclosure and recording rules differ. | Disclosure on every call; recording notice; human approval for anything external. |
| Currency | Claims and losses in different currencies. | Amounts recorded in contract currency with the rate used. |

---

## 7. What we want Brox to test

**The core hypotheses**

1. The most painful step in cross-company failures is gathering evidence from other parties, not deciding fault.
2. A VP Quality will trust an AI-built evidence pack enough to send a claim, if a person approves and every finding cites evidence.
3. Suppliers prefer a specific evidence request with data attached over today's generic 8D request, and will answer faster.
4. Graph-first narrowing (not calling parties the records clear) matters to the people being called: carriers and suppliers dislike being blamed by default.
5. Mid-size manufacturers will pay a platform fee plus a share of extra recovery above a baseline.

**Per persona, please ask**

- **VP Quality:** which of Q1 to Q11 costs you the most time? Would you let an agent call a supplier's quality contact if procurement is copied?
- **Procurement:** would an automated claim damage a single-source relationship? What would make it acceptable?
- **CFO:** what share of supplier-caused cost do you recover today? What proof would make you switch?
- **Legal:** what would you need before an AI-drafted claim leaves the building?
- **Supplier quality manager (the accused):** would you rather answer a call, an email, or a portal with the evidence pack?
- **Carrier dispatcher:** what makes a claim call acceptable versus annoying?
- **Account manager:** what must never happen in front of your customer?
- **Distributor abroad:** which channel and language gets your answer fastest?

**Where we think Recourse does not help (please confirm or challenge)**

- Cases where no evidence exists in any system, so only negotiation is left.
- Strategic suppliers a company will not claim against whatever the evidence.
- Fraud investigations, where calling the suspects would tip them off.

---

## 8. The demo we are building today

**Workflow:** a supplier quality claim, from complaint to corrective action, on the TuringDB chemicals graph (complaint CP-2602, contaminated ethylene).

1. A customer (Brennmoor PET, Germany) calls the Norvane customer line about yellow MEG. The PolyAI agent answers and logs it.
2. The agent loads the stored workflow and traces the graph: 7 contaminated ethylene lots from one supplier site (6.4 ppm acetylene against 0.8 ppm on lots that passed); other suppliers are clean; 7 complaints came through 5 different hauliers, so transport is cleared.
3. It calls only who is left, in parallel: the supplier (Halvard Olefins), the complaint's haulier, and containment for the most exposed customers, with lot lists drafted for account managers. The 4 other hauliers and 120 other customers are not called, and the dashboard shows why.
4. The dashboard shows the workflow live: steps lighting up, the parallel calls, the evidence behind each finding, what the agent will not do, and the history with Halvard.
5. A person approves in Slack. The agent drafts the claim within the EUR 2 million contract cap, refers the EUR 6.9 million above the cap to the risk team, and writes everything to the audit trail.

## Sources

- APQC via AgastyaAI, supplier warranty recovery median: https://www.agastyaai.co/insights/the-median-oem-recovers-35-percent-of-the-warranty-cost-its-suppliers-caused
- NAIC, salvage and subrogation: https://content.naic.org/sites/default/files/cipr-jir-2023-2.pdf
- Verisk ClaimSearch subrogation: https://verisk.com/products/claimsearch-subrogation-solutions
- Infios, freight claims (vendor): https://www.infios.com/en/knowledge-center/blog/how-shippers-can-boost-profitability-by-solving-freight-claims
- HighRadius, deductions (vendor): https://www.highradius.com/insights/finsider/deduction-metrics-enterprises/
- HICX, supplier onboarding survey: https://www.hicx.com/news/just-9-of-buyers-prioritise-suppliers-growth/
- APQC via CFO.com, accounts payable: https://www.cfo.com/accounting-2/2016/07/metric-month-accounts-payable-process-performance/
- IBM Cost of a Data Breach 2025: https://newsroom.ibm.com/2025-07-30-ibm-report-13-of-organizations-reported-breaches-of-ai-models-or-applications,-97-of-which-reported-lacking-proper-ai-access-controls
- Maersk claims timeline: https://www.maersk.com/support/faqs/timeline-to-handle-claim-case
- Timpia automotive 8D case study: https://www.timpia.ai/blog/manufacturing-quality-management-system-software-automotive-case-study
- Industrika 2026, complaint handling: https://jurnal.utb.ac.id/index.php/indstrk/article/download/3260/1513/12648
- CorePiper freight claims 2026 (vendor): https://corepiper.com/blog/state-of-freight-claims-2026
- Cleo via FreightWaves, chargebacks (vendor): https://www.freightwaves.com/news/cleo-otif-failures-cost-cpg-100-billion
- NRF via Repceipt, returns fraud: https://www.repceipt.com/reports/retail-returns-statistics
- TuringDB orchestra-datasets (synthetic): https://github.com/turing-db/orchestra-datasets
