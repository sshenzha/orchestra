"""Tests never ring a real phone or open the live voice call, whatever .env holds.

load_dotenv does not override variables that are already set, so blanking these first keeps every test offline.
"""
import os

for key in ("RECOURSE_TWILIO", "RECOURSE_PHONES", "RECOURSE_VOICE_PARTY"):
    os.environ[key] = "0" if key == "RECOURSE_TWILIO" else ""
