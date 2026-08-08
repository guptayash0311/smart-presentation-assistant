"""ASR Service — wraps Deepgram streaming STT (with mock fallback for local dev)."""

from __future__ import annotations

import base64
import json
import logging
import os
import sys
import threading
import time
import uuid
from typing import Any, Callable, Optional

from flask import Flask, jsonify, request
from flask_cors import CORS
from flask_sock import Sock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from shared.config import get_settings  # noqa: E402
from shared.models.schemas import HealthResponse, TranscriptSegment  # noqa: E402

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("asr-service")

app = Flask(__name__)
CORS(app)
sock = Sock(app)

# In-memory stream sessions: session_id -> callback / state
_streams: dict[str, dict[str, Any]] = {}


@app.get("/health")
def health():
    settings = get_settings()
    mode = "deepgram" if settings.deepgram_api_key else "mock"
    return {**HealthResponse(service="asr").model_dump(), "mode": mode}


@app.post("/streams")
def create_stream():
    """Open an ASR stream; returns stream_id for subsequent WS audio."""
    session_id = request.json.get("session_id") if request.is_json else None
    stream_id = str(uuid.uuid4())
    settings = get_settings()
    _streams[stream_id] = {
        "session_id": session_id,
        "mode": "deepgram" if settings.deepgram_api_key else "mock",
        "segments": [],
        "started_at": time.time(),
        "bytes_received": 0,
    }
    logger.info("created ASR stream %s mode=%s", stream_id, _streams[stream_id]["mode"])
    return jsonify(
        {
            "stream_id": stream_id,
            "ws_url": f"/streams/{stream_id}/audio",
            "mode": _streams[stream_id]["mode"],
        }
    )


@sock.route("/streams/<stream_id>/audio")
def audio_ws(ws, stream_id: str):
    """Receive binary PCM/webm audio chunks; emit transcript JSON messages back."""
    state = _streams.get(stream_id)
    if not state:
        ws.send(json.dumps({"type": "error", "message": "unknown stream"}))
        return

    settings = get_settings()
    if state["mode"] == "deepgram":
        _run_deepgram_stream(ws, stream_id, state, settings.deepgram_api_key)
    else:
        _run_mock_stream(ws, stream_id, state)


@app.get("/streams/<stream_id>/segments")
def get_segments(stream_id: str):
    state = _streams.get(stream_id)
    if not state:
        return jsonify({"error": "not found"}), 404
    return jsonify({"segments": state["segments"]})


@app.delete("/streams/<stream_id>")
def close_stream(stream_id: str):
    state = _streams.pop(stream_id, None)
    if not state:
        return jsonify({"error": "not found"}), 404
    return jsonify({"ok": True, "segments": len(state["segments"])})


# ---------------------------------------------------------------------------
# Deepgram streaming
# ---------------------------------------------------------------------------


def _run_deepgram_stream(ws, stream_id: str, state: dict, api_key: str) -> None:
    """Bridge client WS audio → Deepgram live → transcript events back to client."""
    try:
        from deepgram import DeepgramClient, LiveOptions, LiveTranscriptionEvents
    except ImportError:
        ws.send(json.dumps({"type": "error", "message": "deepgram-sdk not installed"}))
        return

    dg = DeepgramClient(api_key)
    connection = dg.listen.live.v("1")
    done = threading.Event()

    def on_message(*args, **kwargs):
        result = kwargs.get("result") or (args[1] if len(args) > 1 else None)
        if result is None:
            return
        try:
            alt = result.channel.alternatives[0]
            text = (alt.transcript or "").strip()
            if not text:
                return
            is_final = bool(getattr(result, "is_final", False))
            start_ms = int(float(getattr(alt, "start", 0) or 0) * 1000)
            duration_ms = int(float(getattr(alt, "duration", 0) or 0) * 1000)
            seg = TranscriptSegment(
                text=text,
                start_ms=start_ms,
                end_ms=start_ms + duration_ms,
                is_final=is_final,
            )
            if is_final:
                state["segments"].append(seg.model_dump())
            payload = {"type": "transcript", **seg.model_dump()}
            try:
                ws.send(json.dumps(payload))
            except Exception:
                done.set()
        except Exception:
            logger.exception("deepgram message parse error")

    def on_error(*args, **kwargs):
        logger.error("deepgram error: %s %s", args, kwargs)
        done.set()

    connection.on(LiveTranscriptionEvents.Transcript, on_message)
    connection.on(LiveTranscriptionEvents.Error, on_error)

    options = LiveOptions(
        model="nova-2",
        language="en-US",
        smart_format=True,
        interim_results=True,
        encoding="linear16",
        sample_rate=16000,
        channels=1,
    )
    if not connection.start(options):
        ws.send(json.dumps({"type": "error", "message": "failed to start deepgram"}))
        return

    try:
        while not done.is_set():
            raw = ws.receive(timeout=30)
            if raw is None:
                break
            if isinstance(raw, str):
                try:
                    msg = json.loads(raw)
                    if msg.get("type") == "close":
                        break
                    # Allow base64-wrapped audio from JSON clients
                    if msg.get("type") == "audio" and msg.get("data"):
                        chunk = base64.b64decode(msg["data"])
                        state["bytes_received"] += len(chunk)
                        connection.send(chunk)
                except json.JSONDecodeError:
                    pass
            else:
                state["bytes_received"] += len(raw)
                connection.send(raw)
    finally:
        try:
            connection.finish()
        except Exception:
            pass
        logger.info(
            "deepgram stream %s closed bytes=%d segs=%d",
            stream_id,
            state["bytes_received"],
            len(state["segments"]),
        )


# ---------------------------------------------------------------------------
# Mock ASR (local / CI without Deepgram key)
# ---------------------------------------------------------------------------

_MOCK_LINES = [
    "Good morning everyone, thanks for joining today's presentation.",
    "Today I want to cover our Q3 roadmap and the key milestones ahead.",
    "Um, first let's look at customer acquisition which, you know, grew twenty percent.",
    "Our retention numbers are actually stronger than last quarter.",
    "So, moving on, the product team shipped three major features.",
    "I, uh, think the most important one is the new analytics dashboard.",
    "Basically we reduced time-to-insight from days to minutes.",
    "Looking ahead, we will expand into two new market segments.",
    "Any questions before we wrap up? Thank you for your time.",
]


def _run_mock_stream(ws, stream_id: str, state: dict) -> None:
    """Emit canned transcript segments as audio bytes arrive (or on a timer)."""
    idx = 0
    start = time.time()
    last_emit = 0.0
    try:
        while True:
            raw = ws.receive(timeout=5)
            now = time.time()
            if raw is not None:
                if isinstance(raw, str):
                    try:
                        msg = json.loads(raw)
                        if msg.get("type") == "close":
                            break
                        if msg.get("type") == "audio" and msg.get("data"):
                            state["bytes_received"] += len(base64.b64decode(msg["data"]))
                    except json.JSONDecodeError:
                        pass
                else:
                    state["bytes_received"] += len(raw)

            # Emit a segment every ~3s while receiving (or idle with bytes)
            if now - last_emit >= 3.0 and idx < len(_MOCK_LINES):
                t0 = int((now - start) * 1000)
                text = _MOCK_LINES[idx]
                seg = TranscriptSegment(text=text, start_ms=t0, end_ms=t0 + 2500, is_final=True)
                state["segments"].append(seg.model_dump())
                ws.send(json.dumps({"type": "transcript", **seg.model_dump()}))
                idx += 1
                last_emit = now

            if idx >= len(_MOCK_LINES) and raw is None:
                break
    except Exception:
        logger.exception("mock stream error")
    finally:
        logger.info("mock stream %s closed segs=%d", stream_id, len(state["segments"]))


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8002))
    app.run(host="0.0.0.0", port=port, debug=True)
