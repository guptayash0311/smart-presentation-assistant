"""Live Analysis Service — Tier 1 (rule-based) + Tier 2 (LLM) + coverage matching."""

from __future__ import annotations

import logging
import os
import sys
import time
from typing import Any, Optional

from flask import Flask, jsonify, request
from flask_cors import CORS

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from shared.config import get_mongo, get_settings  # noqa: E402
from shared.models.schemas import HealthResponse, LiveScoreEvent  # noqa: E402

try:
    from .coverage import match_coverage, update_coverage_map  # noqa: E402
    from .tier1 import compute_tier1  # noqa: E402
    from .tier2 import compute_tier2  # noqa: E402
except ImportError:
    from coverage import match_coverage, update_coverage_map  # noqa: E402
    from tier1 import compute_tier1  # noqa: E402
    from tier2 import compute_tier2  # noqa: E402

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("analysis")

app = Flask(__name__)
CORS(app)

# Per-session analysis state kept in-process for MVP latency
_state: dict[str, dict[str, Any]] = {}


def _ensure(session_id: str) -> dict[str, Any]:
    if session_id not in _state:
        _state[session_id] = {
            "segments": [],
            "started_at": time.time(),
            "last_tier2_at": 0.0,
            "coverage_map": {},
            "deck_slides": None,
            "last_scores": {},
        }
    return _state[session_id]


@app.get("/health")
def health():
    return HealthResponse(service="analysis").model_dump()


@app.post("/sessions/<session_id>/init")
def init_session(session_id: str):
    """Optionally bind a deck for coverage tracking."""
    body = request.get_json(silent=True) or {}
    st = _ensure(session_id)
    deck_id = body.get("deck_id")
    if deck_id:
        db = get_mongo()
        deck = db.decks.find_one({"deck_id": deck_id}, {"_id": 0})
        if not deck:
            return jsonify({"error": "deck not found"}), 404
        st["deck_slides"] = deck.get("slides", [])
        st["coverage_map"] = {
            str(s["slide_number"]): {
                "covered": False,
                "time_spent_s": 0.0,
                "max_similarity": 0.0,
                "off_topic_flags": 0,
            }
            for s in st["deck_slides"]
        }
    return jsonify({"ok": True, "has_deck": bool(st["deck_slides"])})


@app.post("/sessions/<session_id>/transcript")
def ingest_transcript(session_id: str):
    """
    Accept a transcript segment and return live score events.
    Body: {text, start_ms, end_ms, is_final}
    """
    body = request.get_json(force=True)
    st = _ensure(session_id)
    settings = get_settings()

    if body.get("is_final", True):
        st["segments"].append(body)

    elapsed = time.time() - st["started_at"]
    events: list[dict] = []

    # Tier 1 — every call
    t1 = compute_tier1(st["segments"], settings)
    event = LiveScoreEvent(
        t=round(elapsed, 1),
        fillers_per_min=t1["fillers_per_min"],
        wpm=t1["wpm"],
        pause_count=t1["pause_count"],
        tier="tier1",
        **{k: st["last_scores"].get(k) for k in ("clarity", "confidence", "energy", "current_slide_match", "flag")},
    )

    # Coverage matching on finalized text
    if st["deck_slides"] and body.get("is_final", True) and body.get("text"):
        match = match_coverage(body["text"], st["deck_slides"], settings)
        duration_s = max(0.0, (body.get("end_ms", 0) - body.get("start_ms", 0)) / 1000.0)
        update_coverage_map(st["coverage_map"], match, duration_s, settings)
        event.current_slide_match = match["slide_number"]
        event.flag = match["flag"]
        st["last_scores"]["current_slide_match"] = match["slide_number"]
        st["last_scores"]["flag"] = match["flag"]

    events.append(event.model_dump())
    st["last_scores"].update(
        {
            "fillers_per_min": event.fillers_per_min,
            "wpm": event.wpm,
            "pause_count": event.pause_count,
        }
    )

    # Tier 2 — throttled LLM pass
    now = time.time()
    if now - st["last_tier2_at"] >= settings.tier2_interval_s and st["segments"]:
        st["last_tier2_at"] = now
        t2 = compute_tier2(st["segments"], settings)
        t2_event = LiveScoreEvent(
            t=round(elapsed, 1),
            fillers_per_min=event.fillers_per_min,
            wpm=event.wpm,
            pause_count=event.pause_count,
            clarity=t2["clarity"],
            confidence=t2["confidence"],
            energy=t2["energy"],
            current_slide_match=event.current_slide_match,
            flag=event.flag,
            tier="tier2",
        )
        st["last_scores"].update(
            {
                "clarity": t2["clarity"],
                "confidence": t2["confidence"],
                "energy": t2["energy"],
            }
        )
        events.append(t2_event.model_dump())

    # Persist rolling metrics to session doc if it exists
    db = get_mongo()
    push_doc: dict[str, Any] = {
        "live_metrics": {
            "t": events[-1]["t"],
            "fillers_per_min": events[-1]["fillers_per_min"],
            "wpm": events[-1]["wpm"],
            "pause_count": events[-1]["pause_count"],
            "clarity": events[-1].get("clarity"),
            "confidence": events[-1].get("confidence"),
            "energy": events[-1].get("energy"),
            "current_slide_match": events[-1].get("current_slide_match"),
            "flag": events[-1].get("flag"),
        }
    }
    update: dict[str, Any] = {"$push": push_doc, "$set": {"coverage_map": st["coverage_map"]}}
    db.sessions.update_one({"session_id": session_id}, update)

    return jsonify({"events": events, "coverage_map": st["coverage_map"]})


@app.get("/sessions/<session_id>/state")
def get_state(session_id: str):
    st = _state.get(session_id)
    if not st:
        return jsonify({"error": "not found"}), 404
    return jsonify(
        {
            "segment_count": len(st["segments"]),
            "coverage_map": st["coverage_map"],
            "last_scores": st["last_scores"],
            "has_deck": bool(st["deck_slides"]),
        }
    )


@app.delete("/sessions/<session_id>")
def end_analysis(session_id: str):
    st = _state.pop(session_id, None)
    return jsonify({"ok": True, "had_state": st is not None, "coverage_map": (st or {}).get("coverage_map", {})})


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8004))
    app.run(host="0.0.0.0", port=port, debug=True)
