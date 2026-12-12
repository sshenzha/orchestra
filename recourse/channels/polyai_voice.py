"""A live spoken call through the laptop: PolyAI Dialog-RSN-1 speaks, a judge answers into the mic.

This is the "real call" in the demo. It needs no phone number, so it works today with a
self-serve key. Use a headset: the docs give no echo guidance, and laptop speakers
reaching the mic can cause false barge-ins.

Audio per docs.poly.ai: input PCM16 mono, declared with audio.input.format.rate
(16 kHz here, 512-sample blocks); output arrives as base64 PCM16 24 kHz mono in
response.output_audio.delta. Install: pip install sounddevice numpy (Linux also needs libportaudio2).
"""
from __future__ import annotations

import asyncio
import base64
import json
import threading

from ..config import Settings
from ..models import Answer, CallGoal, Party, PartyResponse, Turn, now_iso
from .base import CALLER_TOOLS, Emit, caller_instructions
from .polyai_realtime import PolyError, PolySession

IN_RATE, OUT_RATE, BLOCK = 16000, 24000, 512


class _Speaker:
    """Plays PCM16 from a byte buffer; clear() drops queued audio when the person talks over the agent."""

    def __init__(self):
        import sounddevice as sd

        self.buf = bytearray()
        self.lock = threading.Lock()
        self.stream = sd.RawOutputStream(samplerate=OUT_RATE, channels=1, dtype="int16", callback=self._cb)
        self.stream.start()

    def _cb(self, outdata, frames, time_info, status):
        need = frames * 2
        with self.lock:
            chunk = bytes(self.buf[:need])
            del self.buf[:need]
        outdata[:] = chunk + b"\x00" * (need - len(chunk))

    def write(self, pcm: bytes) -> None:
        with self.lock:
            self.buf.extend(pcm)

    def clear(self) -> None:
        with self.lock:
            self.buf.clear()

    def close(self) -> None:
        self.stream.stop()
        self.stream.close()


class PolyVoiceChannel:
    name = "polyai_voice"

    def __init__(self, settings: Settings):
        self.settings = settings

    async def contact(self, party: Party, goal: CallGoal, emit: Emit) -> PartyResponse:
        import sounddevice as sd

        if not self.settings.has_poly:
            raise PolyError("POLY_API_KEY is not set")
        resp = PartyResponse(party_sid=party.sid, status="failed", channel_used=self.name)
        answers: dict[str, Answer] = {}
        state = {"ended": False, "summary": ""}

        async def on_tool(name: str, args: dict) -> str:
            if name == "record_answer":
                qid = str(args.get("question_id", ""))
                answers[qid] = Answer(qid, str(args.get("answer", "")), args.get("confirms"), str(args.get("evidence_offered", "")))
                emit("answer", party=party.sid, party_name=party.name, question_id=qid, answer=answers[qid].answer)
                return '{"ok": true}'
            if name == "end_call":
                state["ended"], state["summary"] = True, str(args.get("summary", ""))
                return '{"ok": true}'
            return '{"error": "unknown tool"}'

        extra = {"audio": {"input": {"format": {"type": "audio/pcm", "rate": IN_RATE},
                                     "turn_detection": {"type": "server_vad", "create_response": True}}}}
        loop = asyncio.get_running_loop()
        mic_q: asyncio.Queue[bytes] = asyncio.Queue()

        def mic_cb(indata, frames, time_info, status):
            loop.call_soon_threadsafe(mic_q.put_nowait, bytes(indata))

        speaker = _Speaker()
        mic = sd.RawInputStream(samplerate=IN_RATE, channels=1, dtype="int16", blocksize=BLOCK, callback=mic_cb)
        emit("call_live", party=party.sid, party_name=party.name, message="Live voice call on the laptop. Speak into the mic.")
        try:
            async with PolySession(self.settings.poly_realtime_url, self.settings.poly_api_key,
                                   caller_instructions(goal, party, self.settings.company), CALLER_TOOLS, on_tool,
                                   modalities=("audio",), session_extra=extra, timeout_s=self.settings.call_timeout_s) as s:
                mic.start()

                async def pump_mic():
                    while True:
                        pcm = await mic_q.get()
                        await s.send({"type": "input_audio_buffer.append", "audio": base64.b64encode(pcm).decode()})

                pump = asyncio.create_task(pump_mic())
                await s.add_user_text("(The call has connected. Greet the person and begin.)")
                await s.send({"type": "response.create"})
                agent_words: list[str] = []
                deadline = loop.time() + self.settings.call_timeout_s
                try:
                    while loop.time() < deadline:
                        ev = json.loads(await asyncio.wait_for(s.ws.recv(), max(1.0, deadline - loop.time())))
                        t = ev.get("type", "")
                        if t == "response.output_audio.delta":
                            speaker.write(base64.b64decode(ev.get("delta", "")))
                        elif t == "response.output_audio_transcript.delta":
                            agent_words.append(ev.get("delta", ""))
                        elif t == "input_audio_buffer.speech_started":
                            speaker.clear()  # barge-in
                        elif t.endswith("input_audio_transcription.completed"):
                            text = (ev.get("transcript") or "").strip()
                            if text:
                                resp.transcript.append(Turn("party", text))
                                emit("turn", party=party.sid, party_name=party.name, speaker="party", text=text)
                        elif t == "response.function_call_arguments.done":
                            await s._tool(ev)
                            await s.send({"type": "response.create"})
                        elif t == "response.done":
                            said = "".join(agent_words).strip()
                            agent_words.clear()
                            if said:
                                resp.transcript.append(Turn("agent", said))
                                emit("turn", party=party.sid, party_name=party.name, speaker="agent", text=said)
                            if state["ended"]:
                                await asyncio.sleep(2.5)  # let the goodbye finish playing
                                break
                        elif t == "error":
                            emit("channel_warning", party=party.sid, party_name=party.name,
                                 message=ev.get("error", {}).get("message", "PolyAI error"))
                finally:
                    pump.cancel()
        finally:
            mic.stop()
            mic.close()
            speaker.close()
        resp.answers = answers
        resp.summary = state["summary"] or "Live call ended."
        resp.status = "completed" if answers else "no_answer"
        resp.ended_at = now_iso()
        return resp
