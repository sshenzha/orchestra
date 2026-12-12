# Live phone calls (Twilio + PolyAI) and the dashboard feed

Real calls work today without PolyAI's hosted agent. Twilio rings the phone; our bridge streams the call audio to the
PolyAI Dialog-RSN-1 voice model and back. Tested on 12 Dec with two phones ringing in parallel.

```
phone <-> Twilio <-> cloudflared tunnel <-> scripts/twilio_bridge.py (port 8010) <-> PolyAI realtime
```

## What a call does

1. "Hello, this is an AI agent calling on behalf of Norvane Chemicals. This call is recorded. Could you tell me your name?"
2. **Identity check.** The name is matched loosely (phone transcription turns "Rasal" into "Russell"). One retry; after a second miss the agent shares nothing and ends the call. Answers from unverified people are never used.
3. **One question per party.** Supplier (Halvard Olefins): any process upset in May? Haulier (Ferrovia Chem Rail): were the seals intact?
4. **Decision** from verified answers only: supplier, haulier, shared, or "not proven". Unanswered never counts as cleared. A person always approves.

## Run it

```bash
# .env (use ./scripts/set-secret.sh NAME, never commit): TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_FROM_NUMBER,
# SUPPLIER_PHONE, HAULIER_PHONE (verified caller IDs on a Twilio trial), SUPPLIER_NAME, HAULIER_NAME, POLY_API_KEY

# 1. bridge, in its own environment so `uv sync` elsewhere can't break a live call
PYTHONPATH=. uv run --no-project --python 3.12 --with fastapi --with 'uvicorn[standard]' --with websockets \
  --with numpy --with certifi --with pyyaml --with httpx --with pydantic \
  python -m uvicorn scripts.twilio_bridge:app --host 127.0.0.1 --port 8010

# 2. public tunnel (localhost.run's free tier throttles audio; use cloudflared)
cloudflared tunnel --url http://localhost:8010

# 3. ring both parties in parallel and print the decision
uv run --no-project --with httpx --with pyyaml python scripts/parallel_case.py https://<tunnel>.trycloudflare.com
```

Each call is capped by Twilio at `TWILIO_TIME_LIMIT_S` (default 90 s). Answer within ~15 s or voicemail takes it.

## Dashboard: show the call live on the case details page

`GET http://localhost:8010/events` is a Server-Sent Events stream (CORS open). Each message is one JSON object:

| `kind` | Extra fields | Show it as |
| --- | --- | --- |
| `call_connected` | | the party's lane turns "on call" |
| `agent_said` | `text` | agent bubble in that lane's transcript |
| `person_said` | `text` | party bubble |
| `identity` | `said`, `verified`, `attempt` | badge: verified / not verified |
| `answer` | `question_id`, `answer`, `confirms` | evidence row (yes/no) |
| `call_ended` | | lane done |
| `decision` | `finding`, `identity`, `evidence`, `actions`, `approval` | decision panel + approval |

Every event also has `role` (`supplier` / `haulier`), `party` (display name) and `at` (unix time). On connect the stream
replays the last 200 events, so a page opened mid-call catches up.

```js
const es = new EventSource("http://localhost:8010/events");
es.onmessage = (m) => {
  const ev = JSON.parse(m.data);
  // route by ev.role to that party's lane; switch on ev.kind
};
```

`GET /results` returns the latest answers and decision; `POST /reset` clears them (the call script does this first).
