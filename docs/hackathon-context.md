# Hackathon context

Notes from the Orchestra hackathon kickoff, 12 Dec 2026. The product spec is in [recourse-functional-spec.md](recourse-functional-spec.md).

## Architecture (whiteboard)

![Whiteboard architecture](images/whiteboard-architecture.jpeg)

- **User** watches and approves on the **Dashboard** (executive summary and workflow control).
- **Dashboard** connects to the **Agent** (PolyAI for voice).
- **Agent** consults **TuringDB** for the supply chain graph.
- **Agent** makes parallel calls to the parties: producer, logistics, operations, and others.
- Problem framing: a manufacturing issue with several stakeholders who might be at fault (producers, logistics, operators).
- Open item from the board: check with the organisers that the idea fits.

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
