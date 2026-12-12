# PolyAI setup for the live demo

On stage:

1. A teammate playing **Brennmoor PET** calls the Norvane customer line, a PolyAI number answered by **Agent A**. Agent A takes the complaint and calls our server (`start_case`). The dashboard switches to the new case on its own.
2. Recourse traces and narrows the case, then asks PolyAI to ring each judge's mobile. **Agent B** makes those calls. It fetches its questions from our server (`get_brief`) and sends each answer back (`record_answer`). Answers appear on the dashboard as they are given.
3. Scoring, the claim, approval and write-back run as before.

If any step fails, that party is simulated and the timeline says so. See [Fallbacks](#fallbacks).

## 1. What you can do yourself, and what needs PolyAI (Sammy)

PolyAI environments: Sandbox has no phone connections (test it with the in-app call), so both agents need numbers in **Pre-release** (or Live).

Yourself, in Agent Studio:

- **A number for Agent A** (the customer line): Integrations > Telephony > Add number > Buy Twilio number. Pick **United States**, environment **Pre-release**, then Buy number. Every country except the US and Canada needs regulatory approval first (1 to 7 business days), so do not pick the UK.

Ask PolyAI, as early as possible:

- **Outbound calling** for Agent B in Pre-release, with a number assigned. The docs say it "requires configuration by PolyAI" and there is no setting for it. Ask whether it can call UK mobiles (+44) and run 4 calls at once.
- **Allow our host for functions.** By default, Agent Studio functions can only reach a few services (Slack, Resend, Airtable, Notion, Stripe). Ask them to allow your tunnel host, for example `your-name.ngrok-free.app`.
- **Agents API key.** Check that `POLY_API_KEY` works with the Agents API (`X-API-KEY`). If they issue a separate key, put it in `POLY_AGENTS_API_KEY`.
- Nice to have: the exact header names under which outbound `metadata` appears in `conv.sip_headers`. The functions below also find the call by `conv.caller_number`, so this is not blocking.

## 2. Make the server reachable

```bash
uv run uvicorn recourse.app:app --port 8000
ngrok http 8000      # copy the https URL; a static ngrok domain survives restarts
```

The tunnel makes the API public, so set `RECOURSE_WEBHOOK_KEY` in `.env` to a long random string first. For example: `python -c "import secrets; print(secrets.token_urlsafe(24))"`.

## 3. APIs tab (both agents)

Add one API:

| Field | Value |
| --- | --- |
| Name | `recourse` |
| Base URL | the tunnel URL, the same for sandbox, pre-release and live |
| Auth | API key: header `X-Recourse-Key` with the value of `RECOURSE_WEBHOOK_KEY`. A Bearer token with the same value also works. |

Operations:

| Operation | Method | Path |
| --- | --- | --- |
| `start_case` | POST | `/api/polyai/complaint` |
| `get_brief` | GET | `/api/polyai/brief` |
| `record_answer` | POST | `/api/polyai/answer` |
| `end_call` | POST | `/api/polyai/end` |

## 4. Agent A: Norvane customer line (inbound)

**Greeting**

> Norvane Chemicals customer line. I am an AI assistant and this call is recorded. How can I help?

**Behaviour prompt**

```
You answer the customer line for Norvane Chemicals, a chemicals producer. Callers are business customers.
If the caller reports a problem with a delivery, find out, one question at a time:
1. their company name,
2. the delivery number (it looks like DL followed by six digits; read it back to confirm),
3. what is wrong with the product.
Then call log_complaint and read its reply to the caller. Do not guess the cause, do not promise money or credits.
Keep every turn short and polite.
```

**Function `log_complaint`**. Parameters, all strings: `customer` (the caller's company), `delivery` (the delivery number), `problem` (what is wrong, in the caller's words). Studio writes the `def` line from these parameters, so paste only the body:

```python
r = conv.api.recourse.start_case(json={
    "customer": customer,
    "delivery": delivery,
    "problem": problem,
    "caller_number": conv.caller_number or "",
})
if r.status_code != 200:
    return ("The complaint could not be logged. Apologise and say a person from Norvane quality "
            "will call back within the hour.")
return r.json()["say"] + " Read this to the caller, then ask if there is anything else."
```

## 5. Agent B: Recourse caller (outbound)

Put this agent's id in `POLY_AGENT_ID` in `.env`, and its environment in `POLY_ENVIRONMENT`.

**Greeting.** The disclosure is required on every call:

> Hello, this is an AI agent calling on behalf of Norvane Chemicals. This call is recorded.

**Behaviour prompt**

```
You make short phone calls for the quality team at Norvane Chemicals.
Right after the greeting, call get_call_brief. It tells you who you are speaking to, why you are calling,
and the questions to ask. Say why you are calling, then ask the questions in order, one at a time,
and wait for each answer.
After each answer, call record_answer with: the question id; the answer in one or two plain sentences;
confirms = true if the answer confirms what you asked, false if it denies it; and any document or
reference they offered.
Keep every turn short and polite. Never say who is at fault and never discuss money or liability.
If they ask for a person, say a named person from Norvane quality will call back today.
When every question is answered, thank them, say goodbye, then call end_call with a one-sentence summary.
```

**Function `get_call_brief`** (no parameters):

```python
headers = {k.lower(): v for k, v in (conv.sip_headers or {}).items()}
call_id = next((v for k, v in headers.items() if "recourse_call_id" in k), "")
r = conv.api.recourse.get_brief(params={"call_id": call_id, "number": conv.caller_number or ""})
if r.status_code != 200:
    return "No brief is available. Apologise, say a colleague will call back today, and end the call politely."
b = r.json()
conv.state["recourse_call_id"] = b["call_id"]
questions = "\n".join(f"- {q['id']}: {q['text']}" for q in b["questions"])
return (f"You are speaking to {b['party_name']}. Say why you are calling: {b['reason']}\n"
        f"Purpose: {b['purpose']}\n"
        f"Ask these questions in order, one at a time:\n{questions}")
```

**Function `record_answer`**. Parameters: `question_id` (string), `answer` (string), `confirms` (boolean), `evidence_offered` (string):

```python
r = conv.api.recourse.record_answer(json={
    "call_id": conv.state.get("recourse_call_id") or "",
    "number": conv.caller_number or "",
    "question_id": question_id,
    "answer": answer,
    "confirms": confirms,
    "evidence_offered": evidence_offered or "",
})
left = r.json().get("remaining", []) if r.status_code == 200 else []
if left:
    return "Recorded. Questions still to ask: " + ", ".join(left)
return "Recorded. All questions are answered: thank them, say goodbye, then call end_call."
```

**Function `end_call`**. Parameter: `summary` (string):

```python
conv.api.recourse.end_call(json={
    "call_id": conv.state.get("recourse_call_id") or "",
    "number": conv.caller_number or "",
    "summary": summary,
})
return "Logged. If you have not said goodbye yet, say it now."
```

To hang up from `end_call` itself, return the `hangup` value described on PolyAI's "Return values" docs page instead of the string.

## 6. `.env`

```bash
POLY_AGENT_ID=...                 # Agent B
POLY_ENVIRONMENT=pre-release      # pre-release | live, where Agent B's outbound calling is enabled
# POLY_AGENTS_API_KEY=...         # only if PolyAI gives a key separate from POLY_API_KEY
RECOURSE_PHONES=supplier=+44...,carrier=+44...,customer=+44...
RECOURSE_WEBHOOK_KEY=...
PHONE_CALL_TIMEOUT_S=180          # longest wait for one call before moving on
```

Only parties listed in `RECOURSE_PHONES` get a real call. A role key (`supplier`, `carrier`, `customer`) rings the first party of that role in whatever case runs, so the judges can play "the supplier" or "the haulier" for any complaint; a sid key (`supplier:halvard`) rings only that party. The others stay simulated, so the demo works with any number of judges. Phone numbers stay in `.env`, which git ignores. The dashboard shows only the last 3 digits.

## 7. Rehearse without PolyAI

```bash
RECOURSE_PHONE_DRY_RUN=1 RECOURSE_PHONES="supplier=+447700900001,carrier=+447700900002" \
  uv run uvicorn recourse.app:app --port 8000
uv run scripts/fake_polyai.py     # phones in the complaint, then answers each call with the engine's scripted answers
```

Open http://localhost:8000 first: it switches to the case when the fake complaint arrives.

## Fallbacks

| What fails | What happens |
| --- | --- |
| Outbound calling not enabled, call refused, or nobody picks up | That party is simulated. The timeline says so. |
| Answers cannot reach us (host not allowed, tunnel down) | Same: no answers within `PHONE_CALL_TIMEOUT_S`, so the party is simulated |
| Some questions answered, then the call drops | The answers so far are kept and scored; the rest count as unconfirmed |
| The customer line fails | Start the case from the dashboard button or Slack (`/recourse CP-2602`) |
| Phone calls are not available at all | `RECOURSE_VOICE_PARTY=supplier:halvard` gives one live voice call through the laptop |
