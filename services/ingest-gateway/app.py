"""Ingest Gateway — auth'd sessions, WebSocket audio bridge, live score fan-out."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import sys
import threading
import time
import uuid
from datetime import datetime
from typing import Any, Optional

import requests
from flask import Flask, jsonify, request
from flask_cors import CORS
from flask_sock import Sock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from shared.config import get_mongo, get_redis, get_settings  # noqa: E402
from shared.models.schemas import (  # noqa: E402
    HealthResponse,
    Session,
    SessionStartRequest,
    SessionStartResponse,
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("ingest-gateway")

app = Flask(__name__)
CORS(app)
sock = Sock(app)


def _sign(session_id: str, user_id: str) -> str:
    secret = get_settings().session_secret.encode()
    msg = f"{session_id}:{user_id}".encode()
    return hmac.new(secret, msg, hashlib.sha256).hexdigest()


def _verify(session_id: str, user_id: str, token: str) -> bool:
    expected = _sign(session_id, user_id)
    return hmac.compare_digest(expected, token)


@app.get("/health")
def health():
    return HealthResponse(service="ingest-gateway").model_dump()


@app.post("/sessions")
def start_session():
    """Issue a session token and create the Mongo session document."""
    body = SessionStartRequest(**(request.get_json(force=True) or {}))
    settings = get_settings()
    session = Session(user_id=body.user_id, deck_id=body.deck_id)
    db = get_mongo()
    db.sessions.insert_one(session.model_dump())

    token = _sign(session.session_id, body.user_id)

    # Ephemeral routing state in Redis
    try:
        r = get_redis()
        r.hset(
            f"session:{session.session_id}",
            mapping={
                "user_id": body.user_id,
                "deck_id": body.deck_id or "",
                "token": token,
                "started_at": session.started_at.isoformat(),
            },
        )
        r.expire(f"session:{session.session_id}", 60 * 60 * 4)
    except Exception:
        logger.warning("Redis unavailable — continuing without cache", exc_info=True)

    # Init analysis session (with optional deck)
    try:
        requests.post(
            f"{settings.analysis_service_url}/sessions/{session.session_id}/init",
            json={"deck_id": body.deck_id},
            timeout=10,
        )
    except Exception:
        logger.warning("analysis init failed", exc_info=True)

    resp = SessionStartResponse(
        session_id=session.session_id,
        token=token,
        ws_url=f"{settings.ingest_gateway_ws_url}/ws/sessions/{session.session_id}",
    )
    logger.info("started session %s user=%s deck=%s", session.session_id, body.user_id, body.deck_id)
    return jsonify(resp.model_dump()), 201


@app.post("/sessions/<session_id>/end")
def end_session(session_id: str):
    """Close analysis, generate report."""
    settings = get_settings()
    db = get_mongo()
    db.sessions.update_one(
        {"session_id": session_id},
        {"$set": {"ended_at": datetime.utcnow()}},
    )
    try:
        requests.delete(f"{settings.analysis_service_url}/sessions/{session_id}", timeout=5)
    except Exception:
        pass

    report = None
    try:
        r = requests.post(
            f"{settings.report_service_url}/reports",
            json={"session_id": session_id},
            timeout=60,
        )
        if r.ok:
            report = r.json()
    except Exception:
        logger.exception("report generation failed")

    try:
        get_redis().delete(f"session:{session_id}")
    except Exception:
        pass

    return jsonify({"ok": True, "report": report})


@app.get("/sessions/<session_id>")
def get_session(session_id: str):
    db = get_mongo()
    doc = db.sessions.find_one({"session_id": session_id}, {"_id": 0})
    if not doc:
        return jsonify({"error": "not found"}), 404
    return jsonify(doc)


@sock.route("/ws/sessions/<session_id>")
def session_ws(ws, session_id: str):
    """
    Client protocol:
      → {"type":"auth","user_id":"...","token":"..."}
      → {"type":"audio","data":"<base64 PCM/webm>"}  OR binary frames
      → {"type":"control","action":"end"}
      ← {"type":"transcript", ...}
      ← {"type":"live_score", ...}
      ← {"type":"ack", ...}
    """
    settings = get_settings()
    db = get_mongo()
    session = db.sessions.find_one({"session_id": session_id}, {"_id": 0})
    if not session:
        ws.send(json.dumps({"type": "error", "message": "unknown session"}))
        return

    # Wait for auth
    auth_raw = ws.receive(timeout=15)
    if not auth_raw:
        ws.send(json.dumps({"type": "error", "message": "auth timeout"}))
        return
    try:
        auth = json.loads(auth_raw) if isinstance(auth_raw, str) else json.loads(auth_raw.decode())
    except Exception:
        ws.send(json.dumps({"type": "error", "message": "invalid auth"}))
        return

    user_id = auth.get("user_id") or session["user_id"]
    token = auth.get("token", "")
    if not _verify(session_id, user_id, token):
        ws.send(json.dumps({"type": "error", "message": "unauthorized"}))
        return

    ws.send(json.dumps({"type": "ack", "message": "authenticated", "session_id": session_id}))

    # Open ASR stream
    asr_stream_id = None
    asr_ws = None
    try:
        r = requests.post(
            f"{settings.asr_service_url}/streams",
            json={"session_id": session_id},
            timeout=10,
        )
        r.raise_for_status()
        asr_stream_id = r.json()["stream_id"]
    except Exception:
        logger.exception("failed to open ASR stream")
        ws.send(json.dumps({"type": "error", "message": "ASR unavailable"}))
        return

    stop = threading.Event()

    def asr_reader():
        """Connect to ASR WS and forward transcripts → analysis → client."""
        import websocket as ws_client  # websocket-client

        asr_url = settings.asr_service_url.replace("http://", "ws://").replace("https://", "wss://")
        url = f"{asr_url}/streams/{asr_stream_id}/audio"
        try:
            conn = ws_client.create_connection(url, timeout=10)
        except Exception:
            logger.exception("ASR WS connect failed")
            stop.set()
            return

        nonlocal asr_ws
        asr_ws = conn

        try:
            while not stop.is_set():
                conn.settimeout(1.0)
                try:
                    msg = conn.recv()
                except Exception:
                    continue
                if not msg:
                    break
                try:
                    data = json.loads(msg)
                except json.JSONDecodeError:
                    continue

                if data.get("type") == "transcript":
                    try:
                        ws.send(json.dumps(data))
                    except Exception:
                        stop.set()
                        break

                    if data.get("is_final", True):
                        _forward_to_analysis(ws, session_id, data, settings)
        finally:
            try:
                conn.close()
            except Exception:
                pass

    reader = threading.Thread(target=asr_reader, daemon=True)
    reader.start()

    try:
        while not stop.is_set():
            raw = ws.receive(timeout=60)
            if raw is None:
                break

            if isinstance(raw, (bytes, bytearray)):
                _send_audio_to_asr(asr_ws, bytes(raw))
                continue

            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                continue

            mtype = msg.get("type")
            if mtype == "audio" and msg.get("data"):
                chunk = base64.b64decode(msg["data"])
                _send_audio_to_asr(asr_ws, chunk)
                # Discard raw audio immediately after forward (privacy)
            elif mtype == "control" and msg.get("action") == "end":
                break
            elif mtype == "ping":
                ws.send(json.dumps({"type": "pong", "t": time.time()}))
    finally:
        stop.set()
        if asr_ws:
            try:
                asr_ws.send(json.dumps({"type": "close"}))
                asr_ws.close()
            except Exception:
                pass
        if asr_stream_id:
            try:
                requests.delete(f"{settings.asr_service_url}/streams/{asr_stream_id}", timeout=5)
            except Exception:
                pass
        logger.info("WS closed for session %s", session_id)


def _send_audio_to_asr(asr_ws, chunk: bytes) -> None:
    if asr_ws is None:
        return
    try:
        asr_ws.send(chunk, opcode=0x2)  # binary
    except Exception:
        try:
            asr_ws.send(json.dumps({"type": "audio", "data": base64.b64encode(chunk).decode()}))
        except Exception:
            logger.debug("ASR send failed", exc_info=True)


def _forward_to_analysis(client_ws, session_id: str, segment: dict, settings) -> None:
    try:
        r = requests.post(
            f"{settings.analysis_service_url}/sessions/{session_id}/transcript",
            json={
                "text": segment.get("text"),
                "start_ms": segment.get("start_ms"),
                "end_ms": segment.get("end_ms"),
                "is_final": segment.get("is_final", True),
            },
            timeout=30,
        )
        if not r.ok:
            return
        for event in r.json().get("events", []):
            try:
                client_ws.send(json.dumps(event))
            except Exception:
                break

        # Also append finalized transcript to session (analysis may have pushed null)
        db = get_mongo()
        db.sessions.update_one(
            {"session_id": session_id},
            {
                "$push": {
                    "transcript": {
                        "text": segment.get("text"),
                        "start_ms": segment.get("start_ms"),
                        "end_ms": segment.get("end_ms"),
                        "is_final": True,
                    }
                }
            },
        )
    except Exception:
        logger.exception("analysis forward failed")


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8001))
    app.run(host="0.0.0.0", port=port, debug=True)
