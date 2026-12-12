# Recourse: functional spec

Dec 12, 2026 · @Rasal

## Summary

Recourse is an AI agent that finds out who in a supply chain caused a failure and gets the money back from them. When a product comes back damaged, a batch fails, a shipment arrives short or a claim is paid, Recourse traces the chain of custody in a graph, compares the failed goods with good ones to narrow down who could be at fault, then calls only the parties the records cannot rule out, in parallel. It scores who is at fault with evidence, and files the claim against that party once a human approves.

- **The problem:** when goods fail, the party who pays is usually the one closest to the customer, not the one who caused it. US retailers expected $849.9 billion of returns in 2025, and handling them costs about 30% of the item's value. Upstream, the median manufacturer recovers only 35% of the warranty cost its suppliers caused.
- **Why it is not done today:** finding the cause means a person calling a producer, a carrier, a warehouse and an insurer, often in other countries and time zones. That takes days to weeks per case, so low-value cases are written off and high-value cases are settled late.
- **What changes:** an agent can run the same investigation for cents per case when the data does the work, and for a few pounds when it has to make calls. The graph does most of the work: it clears parties before anyone is phoned, so calls go only where the records cannot answer. Grouping thousands of small failures into one claim per cause makes even a £10 return worth pursuing.
- **Who pays:** whoever absorbs the loss today: marketplaces and retailers, manufacturers, shippers and 3PLs, insurers, and the banks and finance teams that carry disputed invoices.

This spec covers what the product does, not how it is built. The build is described in [CLAUDE.md](../CLAUDE.md) and [README.md](../README.md).

## The problem

The cost of a failure lands on whoever is nearest the customer, and finding the real cause costs more than most cases are worth. So the loss is absorbed, averaged or written off, and the party who caused it never pays and never fixes it.

### The Amazon refund problem

A customer returns a £10 phone case because it arrived cracked. The marketplace refunds them, usually within a day. Nobody asks why it cracked. The cause could be any of these:

- the factory shipped a weak batch
- the packer used the wrong carton
- the ocean or road carrier crushed the pallet
- the fulfilment centre dropped it
- the last-mile driver threw it
- the customer broke it or is abusing returns

Finding out means pulling records from five systems and contacting four or five companies, some in other countries. That costs far more than £10, so the case is closed with a refund. Multiply by millions: Amazon does not publish return numbers, but estimates put its marketplace returns at over $100 billion a year and 1.2 to 1.5 billion packages ([All Things Circular](https://allthingscircular.com/how-amazon-manages-its-100-billion-river-of-returns), [Red Stag](https://redstagfulfillment.com/how-many-amazon-orders-get-returned/), both estimates).

Amazon does recover some of this today, but by averaging, not by cause. First-party vendors pay a **damage allowance**, a flat percentage of what Amazon buys, commonly 2% to 3% and 5% to 6% for electronics ([InsightLeap](https://insightleap.com/blog/selling-on-amazon/amazon-vendor-returns-how-they-work-and-what-they-cost)). A careful vendor pays the same rate as a careless one, and a carrier or warehouse that caused the damage pays nothing.

The shift Recourse makes: if one investigation costs cents instead of hours, the marketplace can attribute every return. It does not call about each £10 case. It groups returns that share a cause (same lot, same lane, same carrier, same warehouse) and pursues the group as one claim. 4,000 cracked phone cases from one supplier lot is a £40,000 claim, which is worth a phone call.

### The same problem at every layer

Every company is both a customer and a supplier, so the flow repeats up the chain. The marketplace claims from the brand, the brand from its manufacturer, the manufacturer from its raw-material supplier, the shipper from its carrier, and the insurer from whoever was at fault.

| Layer | Who absorbs the loss today | Evidence of the gap |
| --- | --- | --- |
| Retail and marketplaces | Retailer refunds the customer | Returns were 15.8% of US retail sales in 2025; processing costs about 30% of item value ([NRF](https://nrf.com/media-center/press-releases/consumers-expected-to-return-nearly-850-billion-in-merchandise-in-2025), [Appriss via Repceipt](https://www.repceipt.com/reports/retail-returns-statistics)) |
| Manufacturers | OEM pays warranty, recovers little from suppliers | Median supplier recovery is 35% of supplier-caused warranty cost ([APQC via AgastyaAI](https://www.agastyaai.co/insights/the-median-oem-recovers-35-percent-of-the-warranty-cost-its-suppliers-caused)) |
| Shippers and 3PLs | Shipper eats freight damage | About half of eligible freight claims are never filed; manual claims take about 47 days ([CorePiper](https://corepiper.com/blog/state-of-freight-claims-2026), vendor data) |
| Insurers | Insurer pays the claim, misses recovery | Missed subrogation estimated at $15 billion a year ([NAIC](https://content.naic.org/sites/default/files/cipr-jir-2023-2.pdf)) |
| CPG suppliers | Retailer deducts from invoices | 60% to 70% of disputed chargebacks are written off ([Cleo via FreightWaves](https://www.freightwaves.com/news/cleo-otif-failures-cost-cpg-100-billion)) |

## Markets

There are six buyer markets, ranked by how fast each can buy. The first two are the beachhead: the loss is large, measurable, and the buyer has a budget line for it today.

| Rank | Market | Buyer | Size of the loss pool | What they recover from |
| --- | --- | --- | --- | --- |
| 1 | Manufacturers (auto, industrial, chemicals, medical devices) | VP Quality, warranty director, CFO | US manufacturers paid $30.37 billion in warranty claims in 2025 ([Reliability Magazine](https://reliamag.com/topics/articles/cost-of-poor-quality-scrap-rework-returns)); med-device remediation is 0.4% to 0.7% of sales ([McKinsey](https://www.mckinsey.com/industries/life-sciences/our-insights/capturing-the-value-of-good-quality-in-medical-devices)) | Raw-material and component suppliers, carriers |
| 2 | Shippers, 3PLs and freight forwarders | Head of logistics, claims manager | Shipper-reported LTL damage rate of 1.24%, average claim $1,796 ([RapidEye, citing Flock Freight](https://rapideyeinspections.com/research/freight-damage-claim-statistics)) | Carriers, warehouses, packers |
| 3 | Retailers and marketplaces | VP Returns or Reverse Logistics, CFO | $849.9 billion US returns in 2025; Amazon estimated above $100 billion | Brands, vendors, carriers, 3PLs |
| 4 | Insurers (cargo, product liability, recall, auto) | Head of claims, subrogation lead | Missed subrogation estimated at $15 billion a year ([NAIC](https://content.naic.org/sites/default/files/cipr-jir-2023-2.pdf)) | The at-fault party and its insurer |
| 5 | CPG brands defending retailer deductions | Credit and collections, AR | Deductions are a median 2% of sales for retail-facing suppliers ([CRF via OrderSync](https://ordersync.io/blog/chargeback-deduction-statistics)) | The retailer (dispute), or their own carrier |
| 6 | Banks and trade finance | Trade operations, supply chain finance | Invoice disputes are named by 29% of US firms as a cause of late payment ([Atradius via AgastyaAI](https://www.agastyaai.co/insights/two-b2b-invoices-in-five-are-overdue-and-the-customers-cash-is-under-half-the-reason)) | Resolves the dispute so the invoice can be paid or financed |

**Where banking fits.** Banks are not the first buyer. They sit in the flow in three places: they fund the disputed invoice (supply chain finance and factoring stall on disputed invoices), they move the money once fault is agreed, and in trade finance they check documents that prove what was shipped and in what condition. A bank partner is a channel to sell to its corporate clients, and a source of payment and shipment evidence.

**Where insurance fits.** Insurers appear twice: as a buyer that wants to recover what it paid, and as a party the agent contacts. A manufacturer's recall cover or a shipper's cargo policy often pays first, then the insurer pursues the at-fault party. Recourse can build that case for them.

The beachhead for the hackathon demo is market 1, a chemical manufacturer recovering from a contaminated raw material, because the sponsor's `petrochem_ops` dataset contains that exact story. Market 3, the marketplace, is the scale story for the pitch.

## Pain points

The same five pains show up in every market: the data is scattered, the parties are outside the company, time windows close, small cases are not worth a person's time, and nobody can prove who did it.

| Stakeholder | Pain | Evidence |
| --- | --- | --- |
| Quality manager | Most of an investigation is finding data, not analysing it | One quality manager: root cause takes about 4 hours, finding the data takes 4 days; 8D closure averaged 11 days ([Timpia case study](https://www.timpia.ai/blog/manufacturing-quality-management-system-software-automotive-case-study)) |
| Quality manager | Complaints run far past the customer's deadline | An automotive plant took 26 days against a 14-day standard ([Industrika, 2026](https://jurnal.utb.ac.id/index.php/indstrk/article/download/3260/1513/12648)); in the sponsor dataset the median complaint takes about 8 days from log to remedy |
| Warranty and finance | Known supplier-caused cost is never recovered | 65% of supplier-caused warranty cost stays with the OEM (APQC median) |
| Recall lead | Tracing who received a bad lot takes hours or days | UK food firms estimate 4 hours to trace a recall; 77% check two or more systems ([Balloon One](https://balloonone.com/industries/food-and-beverage/trace-against-time-product-recall-risk-in-uk-fb)) |
| Logistics and claims | Claims are abandoned because filing costs more than it returns | About 50% of eligible claims filed, 35% to 45% recovered on manual processes ([CorePiper](https://corepiper.com/blog/state-of-freight-claims-2026), vendor data) |
| Logistics and claims | Deadlines are short and differ by carrier and retailer | Amazon shortage disputes have a window of about 30 days ([Kwontified](https://kwontified.com/work/shortage-claims)); US carriers have 120 days to answer a claim |
| Returns and finance | Small cases are written off with no root cause | Firms auto write off deductions below $25 to $50 without research ([CRF via OrderSync](https://ordersync.io/blog/chargeback-deduction-statistics)) |
| Returns and finance | Flat allowances hide who caused the damage | Amazon's damage allowance is a percentage of all receipts, not of the vendor's actual damage |
| Procurement | Suppliers abroad do not answer email | Delays across time zones; suppliers often only respond by phone |
| Fraud and loss prevention | Some returns are not the supplier's fault at all | Retailers estimate 9% of returns are fraudulent ([NRF via Repceipt](https://www.repceipt.com/reports/retail-returns-statistics)) |
| Insurer | Recovery opportunities are spotted late or not at all | About one in four property-liability insurers make no salvage or subrogation recovery ([NAIC](https://content.naic.org/sites/default/files/cipr-jir-2023-2.pdf)) |
| Supplier (the accused party) | Blamed with no evidence, deducted before they can respond | Amazon posts the vendor debit before the vendor reviews it ([iNymbus](https://www.inymbus.com/blog/amazon-vendor-returns-streamlining-return-process)) |

The last row matters for the design. The accused party is also a customer of Recourse. Every claim it files must carry evidence the other side can check, or it turns into one more invalid deduction.

## How it works

A case moves through nine steps. The graph comes first and the phone comes second: the agent only calls a party the records cannot rule out. A human only steps in when the agent is unsure or the money is above a set limit.

&#91;embedded content: Recourse case flow · 9 steps, 1 approval gate\]

1. **Failure arrives.** A return, complaint, damaged delivery, short shipment, failed lab test, warranty claim or paid insurance claim enters from any channel: a marketplace returns feed, ERP, QMS, email, Slack, a phone call, or an API.
2. **Group by cause.** Failures that share a lot, SKU, supplier, lane, carrier, warehouse or time window are grouped into one case. This is what makes £10 returns economic: the agent pursues the group, not the parcel.
3. **Trace the chain.** The agent builds the chain of custody from the company's records: which raw materials, lots, plants, shipments, carriers, warehouses and customers the goods passed through, and which contract governs each hand-off.
4. **Narrow the suspects.** Before anyone is called, the agent compares the failed goods with good goods that went through the same chain. Whatever the failed goods share and the good ones do not is the suspect: the same raw-material lot, the same supplier site, the same carrier, the same warehouse, the same plant alarm. Each party gets a likelihood from the records alone, and one of four decisions: call to find the cause, call for containment (who still holds stock), open an internal ticket, or cleared with no call.
5. **Ask only the parties left.** The agent contacts the shortlist at the same time by voice call, email or portal, in their language. It asks each one for specific evidence: lab results, proof of delivery, temperature logs, packing records, photos. Internal teams get a work item, not a phone call. Parties the graph cleared are listed with the reason they were not called.
6. **Score the fault.** Each candidate cause gets a share of fault and a confidence score, with the graph and call evidence behind it. Shared fault is allowed.
7. **Human approves** when confidence is below the threshold, the amount is above the limit, or the party is a key account. Approval happens in Slack, Teams or the dashboard.
8. **File the claim and track to cash.** The agent files the claim, chargeback, debit note or subrogation demand in the format and within the deadline of that party's contract, then chases it until paid, credited or closed.
9. **Learn the pattern.** The outcome is written back to the graph, so the next similar failure is attributed faster and the supplier or carrier gets a scorecard.

## Functional requirements

Ten modules make up the product. Each requirement has an ID so it can be tracked into the build plan. "Must" is needed for the first paying customer; "Should" follows within the first quarter.

### Users and roles

| Role | What they do in Recourse |
| --- | --- |
| Case owner (quality, claims or returns analyst) | Reviews cases, approves claims above threshold, edits evidence |
| Approver (finance or quality lead) | Approves claims above a money limit or against key accounts |
| Admin | Connects systems, sets thresholds, contacts, contract rules and call scripts |
| External party (supplier, carrier, 3PL, insurer) | Receives calls and emails, uploads evidence, accepts or disputes the claim through a portal link |
| Auditor | Read-only view of every case, decision and recording |

### Modules

| ID | Module | Requirement | Priority |
| --- | --- | --- | --- |
| F1.1 | Intake | Accept failure events from returns feeds, ERP, QMS, WMS, TMS, email, Slack, Teams, phone and API | Must |
| F1.2 | Intake | Normalise each event to one record: what failed, quantity, value, date, reason given, customer, order, lot or serial | Must |
| F1.3 | Intake | Flag likely customer fraud or abuse before any upstream claim is opened | Should |
| F2.1 | Grouping | Group events that share lot, SKU, supplier, lane, carrier, warehouse or time window into one case | Must |
| F2.2 | Grouping | Show the value at stake per case and per group, and skip groups below a set value | Must |
| F3.1 | Chain of custody | Build the path of the goods from raw material to customer, with each hand-off, owner and timestamp | Must |
| F3.2 | Chain of custody | Attach the contract terms for each hand-off: liability caps, claim windows, incoterms, allowances, SLAs | Must |
| F3.3 | Chain of custody | Name missing records instead of guessing (for example, no proof of delivery for a shipment) | Must |
| F4.1 | Hypotheses | List candidate causes ranked by prior likelihood from history and the evidence on file | Must |
| F4.2 | Hypotheses | Decide which parties must be asked and what evidence each must provide | Must |
| F4.3 | Hypotheses | Compare failed goods with good goods from the same chain (same site, same weeks, other sources, other carriers) and give each party a likelihood before any call | Must |
| F4.4 | Hypotheses | Give each party a decision: call for cause, call for containment, internal ticket, or cleared; show why each cleared party is not called | Must |
| F5.1 | Outreach | Contact only the parties the graph cannot clear, at the same time, by voice, email or portal, using the contact on file | Must |
| F5.2 | Outreach | Speak and write in the party's language and business hours; retry on no answer; switch channel after set attempts | Must |
| F5.3 | Outreach | Disclose that the caller is an AI agent and that the call is recorded, at the start of every call | Must |
| F5.4 | Outreach | Capture answers as structured fields plus the transcript, recording and any files uploaded | Must |
| F5.5 | Outreach | Hand a call to a named person if the party asks for a human or the call goes off script | Should |
| F6.1 | Attribution | Assign a share of fault to each party with a confidence score and the evidence for each share | Must |
| F6.2 | Attribution | Allow shared fault and "no fault found"; never force a single culprit | Must |
| F6.3 | Attribution | Explain the decision in plain words a supplier's claims team can check | Must |
| F7.1 | Approval | Route to a human when confidence is below threshold, value is above limit, or the party is a key account | Must |
| F7.2 | Approval | Approve, edit or reject from Slack, Teams or the dashboard, with one click | Must |
| F7.3 | Approval | Two modes: approve each claim, or approve a batch at the end of a run | Should |
| F8.1 | Recovery | File the claim in the counterparty's required format and channel (portal, email, EDI, demand letter) | Must |
| F8.2 | Recovery | Track deadlines per contract and file before the window closes | Must |
| F8.3 | Recovery | Chase until paid, credited, disputed or closed; handle counter-disputes with new evidence | Must |
| F8.4 | Recovery | Post the outcome to ERP or AR as a credit, debit note or receivable | Should |
| F9.1 | Audit | Keep every input, call, message, decision, approval and version, tamper-evident and time-stamped | Must |
| F9.2 | Audit | Replay any case as it stood at the moment of each decision | Should |
| F10.1 | Insight | Scorecard per supplier, carrier, lane and warehouse: failure rate, fault share, recovered amount | Should |
| F10.2 | Insight | Alert when a new failure matches a known pattern, before more units ship | Should |

### Scoring and thresholds

The agent never files a claim it cannot explain. Each case carries three numbers, and admins set the thresholds per market and per counterparty.

- **Fault share** per party, from 0% to 100%, summing to 100% including "customer" and "unknown".
- **Confidence** per share, from 0 to 1, lowered when evidence is missing or parties disagree.
- **Value at stake**, the recoverable amount after contract caps and allowances.

Default rule for the demo: auto-file when confidence is at least 0.85 and value is under EUR 5,000; otherwise ask a human. Any party with a share above zero and confidence below 0.85 also goes to a human.

Confidence comes from two sources, and the dashboard shows both. Graph evidence sets the starting point (for example, failed incoming tests on the suspect lots while the same site's other lots passed). Call answers raise or lower it (for example, the supplier confirms the incident, or denies it, which sends the case to a human).

### Channels

Voice is used for parties outside the company who do not answer email, for urgent containment, and when a party is in another time zone or language. It is used only after the graph step, and only for parties the records cannot rule out. Email and portals carry the claim itself and the documents. Slack and Teams are for the company's own people: approvals, alerts and asking the agent to start a case. Internal teams get a work item in their own system, not a call.

## Use cases and demo scenarios

Three scenarios run on the sponsor's TuringDB datasets today, and one shows the marketplace scale. The figures for scenarios 1 to 3 come from the datasets themselves, which are synthetic.

### Scenario 1, hero demo: contaminated ethylene (manufacturing)

Data: `petrochem_ops`, Norvane Chemicals. In May 2026 a converter upset at the Halvard Rafnes cracker, a tier-2 site behind supplier Halvard Olefins, put acetylene into ethylene delivered to the Teesmouth plant.

- **The trigger:** complaint CP-2602 from Brennmoor PET (Germany), "Yellowish colour in received product", on delivery DL-809080 carried by Ferrovia Chem Rail.
- **What the trace finds:** 7 contaminated raw-material lots (about 9,760 tonnes, received 6 to 19 May) fed 18 ethylene oxide lots and 81 finished lots, shipped in 226 deliveries to 122 customers in 20 countries, invoiced at about €14.07 million. (An earlier draft said 98 finished lots; the graph returns 81.)
- **What the graph rules out before any call:**
  - The 7 suspect lots failed the incoming acetylene test (4.8 to 8.6 ppm, 6.4 on average). The same cracker's other 51 lots in the same weeks passed at about 0.8 ppm, and the other two crackers passed every test. The cause is one supplier site in one window.
  - 7 colour complaints that trace to these lots, from 7 customers, came through 5 different hauliers, so transport is not the shared cause.
  - No plant alarm is linked to the complaint lots, so the plant did not cause it. But the failed ethylene was still used, so Norvane's incoming quality control has a share.
- **Who the agent contacts, in parallel:** Halvard Olefins for the incident record and lab data; Ferrovia Chem Rail, the complaint's haulier, to rule out a dirty tank car and find loads in transit; the two customers with the most affected lots (Elvaston Cosmetics, Pellar Home Care) for stock on hand. Norvane's incoming QC team gets a work item. Not called: the other 4 hauliers and the other 120 customers, who get written notices.
- **The decision:** Halvard Olefins 90% (confidence 0.92), Norvane incoming QC 10% (0.61), Ferrovia Chem Rail 0% (0.88). The agent drafts the claim against Halvard Olefins under the supply contract: the ethylene price plus the customer remedies, capped at the EUR 2 million liability limit, with the EUR 6.9 million above the cap referred to the insurer. It also drafts the customer notices. The low-confidence internal share and the large claim go to the quality manager in Slack.
- **Today vs Recourse:** in the dataset, a complaint takes a median of about 8 days from logging to an agreed remedy. The demo runs the same trace and outreach in minutes.

### Scenario 2: reefer failure to a cargo claim (logistics and insurance)

Data: `global_shipping`, Meridian Line. On 2 September 2026 a reefer carrying vaccines from Aarhus to Singapore failed to end its defrost cycle. The cargo claim is €1,733,733, under survey with Aldermoor Marine Insurance.

- **What the trace finds:** the controller model was named in a maker's bulletin, the upgrade was deferred, and an audit finding says the bulletin was never applied. Eight failures of that controller version happened in the year, and four more such containers are carrying cargo now.
- **What the agent does:** gathers the temperature log, pre-trip inspection and bulletin; contacts the insurer, the shipper and the controller maker in parallel.
- **The decision:** shared fault between the carrier (deferred the fix) and the maker (the defect). The insurer has a subrogation case; the carrier has a recovery claim against the maker; four live containers get a warning before they fail.

### Scenario 3: subrogation at scale (insurance)

Data: `insurance_claims`, Harbourline Mutual, which holds 624 subrogation files and 436 recoveries. The agent reviews paid claims for a third party at fault, contacts that party's insurer, and builds the demand. Same engine, different trigger.

### Scenario 4, scale story: marketplace returns (retail)

Not in the datasets; a generated dataset is needed. A marketplace sees 4,000 returns of one kettle over six weeks, reason "arrived damaged".

- **Grouping and narrowing:** the agent finds 80% of the damaged returns went through one fulfilment centre and one inbound carrier lane; the factory lot is the same as undamaged units shipped elsewhere. The factory is cleared by the records and is not called.
- **Calls:** only the carrier on that lane, for its damage and handling records. The fulfilment centre is internal, so it gets a ticket, not a call.
- **Decision:** fault points to the carrier lane, not the brand. The marketplace files one claim against the carrier and stops charging the brand's damage allowance for that lane.
- **Why it matters:** a single £10 return was never worth a call. 3,200 grouped returns at £25 each is an £80,000 claim.

### Live demo script (3 minutes)

1. Complaint CP-2602 about off-colour MEG starts the case, from the dashboard or a Slack message.
2. The dashboard shows the graph trace growing from the complaint to the lot, back to the contaminated ethylene and the supplier, then forward to every other customer who got product from it.
3. The suspects panel shows what the graph ruled out before any call: one cracker and one window, not the hauliers, not the plant. It lists who will not be called and why.
4. Four conversations start at once, and only with the parties left. One is live: the agent speaks through the laptop and a judge plays Halvard Olefins' quality manager.
5. Fault scores appear with evidence. The internal share is below threshold and the claim is large, so both go to Slack for approval.
6. The approver taps Approve. The claim, the customer notices and the audit record are written back to the graph.

## Edge cases, security and compliance

A wrong claim costs a relationship, so the agent is built to hold back when it is unsure. Every case below has a defined behaviour.

### Edge cases

| Case | What Recourse does |
| --- | --- |
| Fault is shared between parties | Splits the claim by fault share, each with its own evidence |
| The customer caused it, or is abusing returns | Marks "customer" as the cause, opens no upstream claim, passes it to the fraud team |
| No fault can be found | Closes as "no fault found" with the evidence gathered; never forces a culprit |
| A record is missing (no proof of delivery, no lab result) | Names the gap, asks the party that should hold it, lowers confidence until it arrives |
| Parties give conflicting answers | Holds the case, shows both answers side by side, sends it to a human |
| A party does not answer | Retries in business hours, switches channel, then escalates to the account owner before the deadline |
| A party asks for a human | Hands over to the named owner with the full case summary |
| The graph clears a party | Does not call it; lists it on the case with the evidence that cleared it |
| The suspect is an internal team | Opens a work item for that team instead of calling; its share stays low-confidence until someone answers |
| A call fails or the voice service is down | Retries on another channel; the timeline shows the switch; the case never stalls on one call |
| Contract caps liability (for example per-kilo limits on freight) | Claims up to the cap, shows the uncovered remainder, suggests the insurer |
| The claim window is about to close | Files a protective claim with the evidence so far, then adds to it |
| The counterparty disputes | Answers with evidence; if still disputed, routes to a human with a negotiation brief |
| Key account or strategic supplier | Always needs human approval, whatever the score |
| Same failure keeps recurring | Raises a pattern alert and a supplier corrective action request, not only a claim |
| Cross-border party, other language and time zone | Calls in their language within their business hours; claim text in both languages |
| Small value below the set floor | Groups it with similar cases; if the group is still small, logs it for the scorecard only |

### Security

- **Read-mostly access.** Recourse reads systems through scoped, read-only connections. It writes only claims, notes and status, and only after approval.
- **Money never moves on the agent's say-so.** The agent drafts credits and debits; a person or the ERP's own approval flow posts them.
- **Least data.** Calls and emails share only what the counterparty needs: their own shipment, lot and evidence, never other customers' data.
- **Verified contacts.** Calls go to numbers and addresses on file, never to contacts given in an inbound message.
- **Tamper-evident record.** Every case version, call recording and approval is stored with a time stamp and can be replayed.
- **Tenant isolation, encryption at rest and in transit, single sign-on, role-based access, and audit export.** SOC 2 and ISO 27001 are expected by enterprise buyers.

### Compliance

- **AI disclosure.** Every call opens by saying it is an AI agent. The EU AI Act's transparency duty for AI that talks with people applies from 2 August 2026.
- **Call recording.** Parties are told the call is recorded at the start. Consent rules differ by country and US state; the strictest rule applies per call.
- **Personal data.** Consumer data from returns stays minimal and inside the region (UK GDPR, EU GDPR). A DPIA is done per customer deployment. Retention follows the customer's policy.
- **Not legal advice, not binding.** A fault score is evidence for a claim, not a legal finding. Large or disputed claims go to the customer's legal or claims team.
- **Contract terms rule.** Claim windows, caps and formats come from each contract and each counterparty's published rules, and are shown on every claim.
- **Sector rules.** Medical devices and food recalls run on regulators' deadlines (FDA, MHRA, FSA); Recourse supports the evidence but does not replace the regulated recall process.

## Competition and whitespace

Recovery software exists, but each tool works one hand-off in one direction from documents already on file. None of the ones reviewed here investigates across the whole chain, first in the records and then by talking to the parties the records cannot rule out, and then decides who is at fault.

| Category | Examples | What they do | What they do not do |
| --- | --- | --- | --- |
| Deductions recovery (supplier side) | [HighRadius](http://www.highradius.com/product/deductions-management-automation-software), [Glimpse](https://www.tryglimpse.com/product) ($35M Series A), [SPS Revenue Recovery](https://www.supplypike.com/), [iNymbus](http://inymbus.com/) | Pull retailer deductions and documents, dispute invalid ones | Defend the supplier only; do not find the real cause upstream or call anyone |
| Freight claims | [CorePiper](https://corepiper.com/blog/state-of-freight-claims-2026), iNymbus | File and chase carrier claims from shipping documents | One carrier at a time; no fault split across the chain |
| Warranty and supplier recovery | [Tavant](https://tavant.com/products/warranty-ai), Syncron | Adjudicate dealer claims, bill suppliers by contract | Rely on fault already being known; no outreach to parties |
| Insurance subrogation | [Shift Technology](https://www.shift-technology.com/solutions/subrogation) | Spot subrogation chances in claim files, draft demands | Inside the insurer only; no contact with the supply chain |
| Recall and complaint tracing | [demi](https://godemi.com/en-gb/use-cases/recall-narrow-the-scope-notify-prove-effectiveness), [Nataraja Labs](https://natarajalabs.com/industries/manufacturing/customer-complaint-containment), Zelthy | Trace affected lots and customers, draft notices | Stop at the draft; no fault attribution or cost recovery |
| Supplier calling agents | [ConverSight](https://conversight.ai/ai-agents/supply-assurance), [Outlast](http://outlastai.com/), [Heizen](https://www.heizen.work/voice) | Call suppliers about late POs and quotes | One supplier, one question; no investigation or claim |

**Whitespace.** Recourse is the investigator that sits above these tools. It decides who is at fault across the chain, and then a deductions, freight-claims or subrogation tool can be the place the claim is filed. That makes the current vendors integration partners, not rivals.

**Why now.** Three things changed: agents can now hold a phone call and fill structured fields reliably; graph databases can trace a 7 to 9 hop chain of custody in seconds; and cost per investigation has fallen far enough to make a £10 case worth grouping.

**Why this team.** Rasal has shipped production voice AI (InTouchNow, NHS practices) and built agentic pipelines for insurer integrations at Kota. Shihao \[add his line\].

## Business model and unit economics

Recourse is paid out of money it recovers, so the buyer carries no risk before value shows up. Recovery firms already work this way: 20% to 30% of successful recoveries commonly go to recovery-service fees ([Cleo via FreightWaves](https://www.freightwaves.com/news/cleo-otif-failures-cost-cpg-100-billion)).

| Model | Who it suits | Price (illustrative) |
| --- | --- | --- |
| Share of recovered value | Retailers, manufacturers, shippers | 15% to 20% of cash recovered |
| Platform fee plus lower share | Large enterprises that want a fixed budget line | Annual fee per business unit plus 5% to 10% |
| Per investigation | Insurers, 3PLs running their own claims teams | Fee per case worked, tiered by depth |

### Cost per case

Most cases never need a call. The agent works in three tiers and stops at the cheapest one that reaches a confident answer.

1. **Data only:** grouping, tracing and narrowing from records. This tier decides who never gets contacted. Target cost: pennies per event.
2. **Written outreach:** email or portal requests for evidence. Target cost: under £1 per case.
3. **Voice:** parallel calls, only to the parties the graph cannot clear, when they do not respond in writing or the case is urgent or large. Target cost: a few pounds per group, not per item. In the hero demo the graph cuts 5 hauliers and 122 customers down to 4 calls.

### Worked examples (illustrative assumptions, not forecasts)

**Marketplace.** Assume 100,000 returns a day at an average £10, or £365 million a year. If 10% have an upstream party at fault and half of that is recovered, that is £18.25 million a year. At 2p per return for data work and £3 for each of 200 grouped calls a day, running cost is about £0.95 million. A 20% share earns Recourse about £3.65 million a year from that customer.

**Manufacturer.** An OEM with $50 million a year of supplier-caused warranty cost recovers $17.5 million at the 35% median. Raising recovery to 60% adds $12.5 million a year; a 20% share is $2.5 million.

**Shipper.** CorePiper's model of a shipper with 500 freight exceptions a month moving from manual to automated filing adds about $3.6 million a year in recovered claims ([CorePiper](https://corepiper.com/blog/state-of-freight-claims-2026), vendor estimate).

### Go to market

1. **Design partners:** two mid-size manufacturers and one 3PL, paid on recovery only, for 90 days.
2. **Land:** one failure type at one site (contaminated material or freight damage), then add types.
3. **Expand:** add the insurer and the bank as parties in the same case, then sell to them directly.
4. **Channel:** deductions and claims vendors can resell Recourse as their investigation layer.

## Open questions

- [ ] Name: is "Recourse" free to use as a product and domain name?
- [ ] Brox: do buyers trust an AI fault score enough to send a claim on it, and do they want approval per claim or per batch?
- [ ] Brox: which channel do suppliers and carriers answer fastest: call, email or portal?
- [ ] What share of marketplace returns has an upstream party at fault? Public figures are weak; a design partner's data is needed.
- [ ] Will counterparties accept a claim built by an agent, or insist on a human sender?
- [ ] Which first market for the company after the hackathon: manufacturing (bigger cases) or 3PLs (more cases, faster sales)?
- [ ] Shihao's role and one-line background for the team section.

## Sources

The dataset figures in the scenarios come from the sponsor's synthetic TuringDB datasets ([orchestra-datasets](https://github.com/turing-db/orchestra-datasets)). Figures marked as vendor data or estimates come from companies that sell in this market.

- [NRF, 2025 returns press release](https://nrf.com/media-center/press-releases/consumers-expected-to-return-nearly-850-billion-in-merchandise-in-2025)
- [Repceipt, retail returns statistics (Appriss and NRF figures)](https://www.repceipt.com/reports/retail-returns-statistics)
- [All Things Circular, Amazon's returns estimate](https://allthingscircular.com/how-amazon-manages-its-100-billion-river-of-returns)
- [Red Stag Fulfillment, Amazon return volume estimate](https://redstagfulfillment.com/how-many-amazon-orders-get-returned/)
- [InsightLeap, Amazon vendor returns and damage allowance](https://insightleap.com/blog/selling-on-amazon/amazon-vendor-returns-how-they-work-and-what-they-cost)
- [iNymbus, Amazon RTV process](https://www.inymbus.com/blog/amazon-vendor-returns-streamlining-return-process)
- [AgastyaAI, APQC supplier warranty recovery median](https://www.agastyaai.co/insights/the-median-oem-recovers-35-percent-of-the-warranty-cost-its-suppliers-caused)
- [Reliability Magazine, warranty claims 2025](https://reliamag.com/topics/articles/cost-of-poor-quality-scrap-rework-returns)
- [McKinsey, cost of quality in medical devices](https://www.mckinsey.com/industries/life-sciences/our-insights/capturing-the-value-of-good-quality-in-medical-devices)
- [Timpia, automotive 8D case study](https://www.timpia.ai/blog/manufacturing-quality-management-system-software-automotive-case-study)
- [Industrika, complaint handling time study](https://jurnal.utb.ac.id/index.php/indstrk/article/download/3260/1513/12648)
- [Balloon One, Trace Against Time](https://balloonone.com/industries/food-and-beverage/trace-against-time-product-recall-risk-in-uk-fb)
- [CorePiper, 2026 State of Freight Claims](https://corepiper.com/blog/state-of-freight-claims-2026)
- [RapidEye, freight damage statistics](https://rapideyeinspections.com/research/freight-damage-claim-statistics)
- [OrderSync, deduction statistics (CRF survey)](https://ordersync.io/blog/chargeback-deduction-statistics)
- [FreightWaves, Cleo OTIF report](https://www.freightwaves.com/news/cleo-otif-failures-cost-cpg-100-billion)
- [Kwontified, Amazon shortage claims case](https://kwontified.com/work/shortage-claims)
- [NAIC, salvage and subrogation study](https://content.naic.org/sites/default/files/cipr-jir-2023-2.pdf)
- [AgastyaAI, Atradius late payment reasons](https://www.agastyaai.co/insights/two-b2b-invoices-in-five-are-overdue-and-the-customers-cash-is-under-half-the-reason)
