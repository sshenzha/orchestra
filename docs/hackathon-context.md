# Hackathon context

Notes from the Orchestra hackathon kickoff, 12 Dec 2026. The product spec is in [recourse-spec.md](recourse-spec.md).

## Architecture (whiteboard)

![Whiteboard architecture](images/whiteboard-architecture.jpeg)

- **User** watches and approves on the **Dashboard** (executive summary and workflow control).
- **Dashboard** connects to the **Agent** (PolyAI for voice).
- **Agent** consults **TuringDB** for the supply chain graph.
- **Agent** makes parallel calls to the parties: producer, logistics, operations, and others.
- Problem framing: a manufacturing issue with several stakeholders who might be at fault (producers, logistics, operators).
- Open item from the board: check with the organisers that the idea fits.

### Changes since the whiteboard

- **Graph first, phone second.** The agent no longer calls every party. It traces the chain in TuringDB, compares the failed goods with good goods from the same chain, and calls only the parties the graph cannot rule out. Everyone else is listed with the evidence that cleared them. In the demo, 5 hauliers and 122 customers come down to 4 calls.
- **Operations gets a ticket, not a call.** Internal teams (Norvane's own plant and quality control) get a `WorkItem` in the graph.
- **A separate orchestrator does the reasoning.** PolyAI is the voice of each conversation, not the brain. This follows PolyAI's kickoff advice to pair their speech-to-speech model with our own agent code.
- **Write-back.** Every decision goes back into TuringDB as `AgentAction` nodes, with a `WorkItem` for the approver. Approval in Slack or the dashboard updates them.

## Data

We use TuringDB's `petrochem_ops` graph (Norvane Chemicals). It is the only dataset that follows a product from supplier to production to delivery to customer complaint, and its planted stories put the fault in different places:

- Contaminated ethylene, May 2026: the supplier is at fault. This is our demo, starting from complaint `CP-2602`.
- C-425 vacuum loss, August 2026: the plant is at fault (the Tessaro Fibres complaint).
- K-210 compressor trip, September 2026: late deliveries caused by deferred maintenance.

`global_shipping` (reefer failure, shared fault between carrier and controller maker) is the stretch scenario. The graph has no phone numbers or contracts, so `data/parties.yaml` adds them.

## PolyAI

- Self-serve: the Dialog-RSN-1 realtime model over WebSocket with our API key. We use it for every conversation, and in audio mode for the live call through the laptop.
- Not self-serve: outbound phone calls. PolyAI must enable them for the project and issue a separate token. Ask Sammy. Do not request UK numbers (approval takes days).

## Judging

### Orchestra main prize

![Orchestra judging criteria](images/judging-orchestra.jpeg)

The criteria are AI-native functionality, market fit, coherence, design, deployability and security.

### Best design (live demo, out of 100)

![Design judging criteria](images/judging-design.jpeg)

| Criterion | Points |
| --- | --- |
| Clarity of the job | 25 |
| Trust in the agent | 25 |
| Specificity | 20 |
| Consistency and craft | 20 |
| Works live | 10 |

### Originator prize (optional, £500 for the best agent sessions)

- The judges score your best single session. Longer sessions on problems that are harder for today's AI models score higher.
- Event code: `violet-bison-1120`
- To capture a session, install the tool before you start coding: https://originator-inc.github.io/hackathon-lsc/agentorchestrate
- Or upload sessions at the end: https://session-upload.originator.inc/hackathon/upload
- Sessions you enter become Originator's. You keep full rights to what you build.
