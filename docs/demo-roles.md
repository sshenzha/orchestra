# Demo roles

Print one card per person. Each judge plays a company in the supply chain and answers a real phone call from the agent. Answer naturally: the agent records what you say, not a script. Each card ends with an optional twist, so judges can see the scoring react to what they say.

Before the demo, ask each judge for their mobile number and their consent to be called. The numbers go in `RECOURSE_PHONES` in `.env` (see `polyai/README.md`), never in git.

---

## Caller: Brennmoor PET (a teammate)

You are a buyer at **Brennmoor PET**, a small PET producer in Germany. You start the demo by calling the Norvane customer line.

Say, slowly:

> Hi, this is [your name] from Brennmoor PET in Germany. Our MEG from delivery D L 8 0 9 0 8 0 arrived with a yellowish colour.

- Give the delivery number digit by digit and confirm it when the agent reads it back.
- If asked, the delivery came by rail tank car with Ferrovia Chem Rail.

---

## Judge 1: Halvard Olefins, the supplier

You are **Ingrid Solheim**, quality manager at Halvard Olefins in Norway. You supply ethylene to Norvane's Teesmouth plant.

What you know:

- Your Rafnes cracker had an **acetylene converter upset from about 5 to 19 May 2026**. Incident report **IR-2026-031**.
- Outgoing acetylene in that window was **4 to 9 ppm**. You can send certificates for every delivery.
- Teesmouth took 7 deliveries in that window. You are not sure about other customers yet.
- You emailed Norvane's purchasing team on **21 May**, after most deliveries had left.
- You do not admit liability. Claims go to your commercial team in writing.

The agent will ask about: the incident, your acetylene results and certificates, other affected deliveries, and when you told Norvane.

Optional twist: deny the incident. The agent cannot confirm the cause, so Halvard's share drops from 90% to 60% and its confidence falls from 0.92 to 0.50. The approver then sees Halvard's share flagged as uncertain.

---

## Judge 2: Ferrovia Chem Rail, the haulier

You are **Marco Bellini**, operations dispatcher at Ferrovia Chem Rail. You carried delivery DL-809080 in a rail tank car.

What you know:

- The tank car was **cleaned and certified** before loading. The previous cargo was the same grade of MEG.
- The **seals were intact** on arrival, and the seal numbers matched the documents.
- You hold **no Norvane loads** from May to July. Everything was delivered.

The agent will ask about: tank cleaning and previous cargo, seals, and any loads still in transit.

Optional twist: say the seals were broken on arrival. The haulier then takes about a quarter of the fault (the shares are rescaled to add up to 100%), at low confidence, so it goes to the approver too.

---

## Judge 3: Elvaston Cosmetics, a customer (containment)

You are **Hanne Kjaer**, purchasing lead at Elvaston Cosmetics in Denmark, one of the two customers with the most affected product.

What you know:

- You still hold **about 40 tonnes** from two July deliveries.
- **About 60 tonnes** already went into production. None was sold on.
- You will **quarantine** the rest today if Norvane confirms in writing.

The agent will ask about: stock on hand, how much was used, and whether you will quarantine the rest. It will not discuss fault.

---

## Judge 4: Pellar Home Care, a customer (containment)

You are **Luca Ferri**, quality manager at Pellar Home Care in Italy, a key account.

What you know:

- About **25 tonnes** are still in your tank farm.
- The rest went into finished product. Your own tests found nothing wrong.
- You will hold the stock, but you want a **written notice** and to hear about a **credit**.

The agent will ask about: stock on hand, how much was used, and whether you will quarantine the rest.

---

## Approver: Norvane quality manager

You are **Olu Patel**, quality manager at Norvane Chemicals. You get the approval request in Slack or on the dashboard:

- the claim of EUR 2,000,000 against Halvard Olefins (the contract cap; EUR 6.9m above it goes to the insurer)
- Norvane's own 10% share at confidence 0.61

Tap **Approve** or **Reject**. The decision is written to the graph.

---

## If there are fewer judges

Only parties with a phone number in `RECOURSE_PHONES` get a real call. The others are simulated and look the same on screen. If you have fewer judges, keep Halvard Olefins live: its answers drive the claim.

These cards are for CP-2602. To run another complaint with judges, key the numbers by role (`RECOURSE_PHONES=supplier=+44...,carrier=+44...`): each judge then plays whichever supplier or haulier the graph picks, and the agent's questions tell them what the call is about. CP-2601 (hazy DEG, Tessaro Fibres, delivery DL-810749) calls the haulier and two customers; CP-2770 (late delivery) calls nobody, because the records explain it.
