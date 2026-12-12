# Slack setup (about 5 minutes)

1. Go to https://api.slack.com/apps, click **Create New App → From an app manifest**, pick your workspace, and paste `slack/manifest.yaml`. Click **Create**.
2. **Install App → Install to Workspace**, then **Allow**.
3. **Basic Information → App-Level Tokens → Generate Token and Scopes**: name it `socket`, add the scope `connections:write`, generate. Copy the `xapp-...` token and save it:
   `./scripts/set-secret.sh SLACK_APP_TOKEN`
4. **OAuth & Permissions**: copy the **Bot User OAuth Token** (`xoxb-...`) and save it:
   `./scripts/set-secret.sh SLACK_BOT_TOKEN`
5. In Slack, create a public channel (for example `#recourse`) and invite the bot: type `/invite @Recourse` in it.
6. Get the channel ID: open the channel name at the top → the ID (`C0...`) is at the bottom of the About tab. Save it:
   `./scripts/set-secret.sh SLACK_CHANNEL_ID`
7. Optional: if the dashboard is not at http://localhost:8000 for the people in Slack, save its address:
   `./scripts/set-secret.sh RECOURSE_PUBLIC_URL`
8. Run the server: `uv run uvicorn recourse.app:app --port 8000`. The start-up line should say `slack=True`.

Try it in the channel: `/recourse CP-2602` or `@Recourse yellow MEG from Brennmoor PET`. The bot replies at once, works in the thread, and posts Approve / Reject buttons there when it needs you. Cases started from the dashboard still send their approval to `SLACK_CHANNEL_ID`.

If nothing happens: check the server log for `[slack]` lines, make sure Socket Mode is on (Settings → Socket Mode), and reinstall the app after any scope change.
