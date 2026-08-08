"""Report + Memory Service — post-session scorecard and longitudinal profile."""

from __future__ import annotations

import logging
import os
import sys
from datetime import datetime
from statistics import mean
from typing import Any, Optional

from flask import Flask, jsonify, request
from flask_cors import CORS

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from shared.config import get_mongo, get_settings  # noqa: E402
from shared.models.schemas import (  # noqa: E402
    CoverageSummary,
    HealthResponse,
    LongitudinalProfile,
    Report,
    SessionScores,
    TrendDeltas,
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("report-service")

app = Flask(__name__)
CORS(app)


@app.get("/health")
def health():
    return HealthResponse(service="report").model_dump()


@app.post("/reports")
def generate_report():
    """
    Body: {session_id}
    Aggregates session metrics, builds coverage summary, updates user profile.
    """
    body = request.get_json(force=True)
    session_id = body.get("session_id")
    if not session_id:
        return jsonify({"error": "session_id required"}), 400

    db = get_mongo()
    session = db.sessions.find_one({"session_id": session_id}, {"_id": 0})
    if not session:
        return jsonify({"error": "session not found"}), 404

    # Mark ended if not already
    if not session.get("ended_at"):
        ended = datetime.utcnow()
        db.sessions.update_one(
            {"session_id": session_id},
            {"$set": {"ended_at": ended}},
        )
        session["ended_at"] = ended

    scores = _aggregate_scores(session)
    coverage = _coverage_summary(session.get("coverage_map") or {})
    tips, summary = _generate_narrative(session, scores, coverage)
    deltas = _update_longitudinal(db, session["user_id"], scores)

    report = Report(
        session_id=session_id,
        user_id=session["user_id"],
        scores=scores,
        coverage_summary=coverage if session.get("deck_id") else None,
        tips=tips,
        summary=summary,
        trend_deltas=deltas,
    )
    db.reports.insert_one(report.model_dump())
    logger.info("report %s for session %s", report.report_id, session_id)
    return jsonify(report.model_dump(mode="json")), 201


@app.get("/reports/<report_id>")
def get_report(report_id: str):
    db = get_mongo()
    doc = db.reports.find_one({"report_id": report_id}, {"_id": 0})
    if not doc:
        return jsonify({"error": "not found"}), 404
    return jsonify(doc)


@app.get("/reports")
def list_reports():
    user_id = request.args.get("user_id")
    if not user_id:
        return jsonify({"error": "user_id required"}), 400
    db = get_mongo()
    docs = list(
        db.reports.find({"user_id": user_id}, {"_id": 0}).sort("created_at", -1).limit(50)
    )
    return jsonify(docs)


@app.get("/users/<user_id>/profile")
def get_profile(user_id: str):
    db = get_mongo()
    user = db.users.find_one({"user_id": user_id}, {"_id": 0})
    if not user:
        return jsonify({"error": "not found"}), 404
    return jsonify(user)


@app.post("/users")
def upsert_user():
    body = request.get_json(force=True)
    email = body.get("email")
    if not email:
        return jsonify({"error": "email required"}), 400
    db = get_mongo()
    existing = db.users.find_one({"email": email}, {"_id": 0})
    if existing:
        return jsonify(existing)
    from shared.models.schemas import User

    user = User(email=email, goals=body.get("goals") or [])
    db.users.insert_one(user.model_dump())
    return jsonify(user.model_dump(mode="json")), 201


# ---------------------------------------------------------------------------
# Aggregation helpers
# ---------------------------------------------------------------------------


def _avg_metric(metrics: list[dict], key: str) -> Optional[float]:
    vals = [m[key] for m in metrics if m.get(key) is not None]
    return round(mean(vals), 3) if vals else None


def _aggregate_scores(session: dict) -> SessionScores:
    metrics = session.get("live_metrics") or []
    fillers = _avg_metric(metrics, "fillers_per_min") or 0.0
    wpm = _avg_metric(metrics, "wpm") or 0.0
    clarity = _avg_metric(metrics, "clarity") or 0.5
    energy = _avg_metric(metrics, "energy") or 0.5
    confidence = _avg_metric(metrics, "confidence") or 0.5

    # Filler score: 0 fillers/min → 1.0; 12+/min → ~0
    filler_score = max(0.0, min(1.0, 1.0 - fillers / 12.0))
    # Ideal WPM band ~120–160
    if 120 <= wpm <= 160:
        pacing = 1.0
    elif wpm < 120:
        pacing = max(0.0, wpm / 120.0)
    else:
        pacing = max(0.0, 1.0 - (wpm - 160) / 80.0)

    engagement = round((clarity + energy + confidence) / 3.0, 3)

    return SessionScores(
        engagement=engagement,
        energy=round(energy, 3),
        pacing=round(pacing, 3),
        filler_score=round(filler_score, 3),
        clarity=round(clarity, 3),
        confidence=round(confidence, 3),
    )


def _coverage_summary(coverage_map: dict) -> CoverageSummary:
    full, partial, skipped = [], [], []
    off_topic = 0.0
    for key, entry in coverage_map.items():
        n = int(key)
        covered = entry.get("covered", False)
        t = entry.get("time_spent_s", 0.0)
        sim = entry.get("max_similarity", 0.0)
        off_topic += entry.get("off_topic_flags", 0) * 3.0  # rough seconds proxy
        if covered and t >= 8:
            full.append(n)
        elif covered or sim > 0.3:
            partial.append(n)
        else:
            skipped.append(n)
    total = max(len(coverage_map), 1)
    pct = round(100.0 * (len(full) + 0.5 * len(partial)) / total, 1)
    return CoverageSummary(
        slides_fully_covered=sorted(full),
        slides_partially_covered=sorted(partial),
        slides_skipped=sorted(skipped),
        off_topic_seconds=round(off_topic, 1),
        coverage_pct=pct,
    )


def _pct_delta(current: float, history: list[float]) -> Optional[float]:
    if not history:
        return None
    baseline = mean(history[-5:])
    if baseline == 0:
        return None
    return round(100.0 * (current - baseline) / abs(baseline), 1)


def _update_longitudinal(db, user_id: str, scores: SessionScores) -> TrendDeltas:
    user = db.users.find_one({"user_id": user_id})
    if not user:
        from shared.models.schemas import User

        # Create a stub user if missing
        stub = User(user_id=user_id, email=f"{user_id}@local.dev")
        db.users.insert_one(stub.model_dump())
        user = stub.model_dump()

    profile = user.get("longitudinal_profile") or LongitudinalProfile().model_dump()
    fillers_proxy = round(1.0 - scores.filler_score, 3)  # higher = more fillers

    deltas = TrendDeltas(
        filler_rate_delta_pct=_pct_delta(fillers_proxy, profile.get("filler_rate_trend", [])),
        clarity_delta_pct=_pct_delta(scores.clarity, profile.get("clarity_trend", [])),
        wpm_delta_pct=None,
        energy_delta_pct=_pct_delta(scores.energy, profile.get("energy_trend", [])),
    )

    parts = []
    if deltas.filler_rate_delta_pct is not None:
        direction = "down" if deltas.filler_rate_delta_pct < 0 else "up"
        parts.append(
            f"your filler rate is {direction} {abs(deltas.filler_rate_delta_pct):.0f}% "
            f"from your last {min(5, len(profile.get('filler_rate_trend', [])) or 1)} sessions"
        )
    if deltas.clarity_delta_pct is not None and abs(deltas.clarity_delta_pct) >= 5:
        direction = "up" if deltas.clarity_delta_pct > 0 else "down"
        parts.append(f"clarity is {direction} {abs(deltas.clarity_delta_pct):.0f}%")
    deltas.message = "; ".join(parts).capitalize() if parts else "First scored session — baseline set."

    profile["filler_rate_trend"] = (profile.get("filler_rate_trend") or []) + [fillers_proxy]
    profile["clarity_trend"] = (profile.get("clarity_trend") or []) + [scores.clarity]
    profile["energy_trend"] = (profile.get("energy_trend") or []) + [scores.energy]
    profile["confidence_trend"] = (profile.get("confidence_trend") or []) + [scores.confidence]
    profile["engagement_trend"] = (profile.get("engagement_trend") or []) + [scores.engagement]
    profile["session_count"] = int(profile.get("session_count") or 0) + 1

    # Keep last 50 points
    for k in (
        "filler_rate_trend",
        "clarity_trend",
        "energy_trend",
        "confidence_trend",
        "engagement_trend",
        "wpm_trend",
    ):
        if k in profile and isinstance(profile[k], list):
            profile[k] = profile[k][-50:]

    db.users.update_one({"user_id": user_id}, {"$set": {"longitudinal_profile": profile}})
    return deltas


def _generate_narrative(
    session: dict,
    scores: SessionScores,
    coverage: CoverageSummary,
) -> tuple[list[str], str]:
    settings = get_settings()
    if settings.anthropic_api_key:
        try:
            return _claude_tips(session, scores, coverage, settings.anthropic_api_key)
        except Exception:
            logger.exception("LLM tips failed; using template")

    tips: list[str] = []
    if scores.filler_score < 0.7:
        tips.append("Catch yourself on filler words — pause silently instead of saying 'um' or 'like'.")
    if scores.pacing < 0.7:
        tips.append("Aim for 120–160 words per minute; practice with a timer on your next dry run.")
    if scores.clarity < 0.65:
        tips.append("Lead each point with a one-sentence headline before the details.")
    if coverage.slides_skipped:
        tips.append(
            f"You skipped slides {', '.join(map(str, coverage.slides_skipped[:5]))}. "
            "Add a quick verbal checkpoint per slide next time."
        )
    if not tips:
        tips.append("Strong delivery — keep the same structure and try a tighter close next session.")

    summary = (
        f"Engagement {scores.engagement:.0%}, clarity {scores.clarity:.0%}, "
        f"filler score {scores.filler_score:.0%}."
    )
    if session.get("deck_id"):
        summary += f" Deck coverage {coverage.coverage_pct:.0f}%."
    return tips[:3], summary


def _claude_tips(session, scores, coverage, api_key: str) -> tuple[list[str], str]:
    import anthropic
    import json
    import re

    client = anthropic.Anthropic(api_key=api_key)
    transcript = " ".join(s.get("text", "") for s in (session.get("transcript") or [])[-40:])
    prompt = (
        "You are a concise communication coach. Given scores and a transcript excerpt, "
        "return JSON: {\"summary\": str, \"tips\": [str, str, str]} — tips must be concrete next actions.\n"
        f"Scores: {scores.model_dump()}\n"
        f"Coverage: {coverage.model_dump()}\n"
        f"Transcript excerpt:\n{transcript[:2500]}"
    )
    msg = client.messages.create(
        model="claude-3-5-haiku-latest",
        max_tokens=300,
        messages=[{"role": "user", "content": prompt}],
    )
    raw = msg.content[0].text.strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.S)
    data = json.loads(raw)
    tips = list(data.get("tips") or [])[:3]
    return tips, str(data.get("summary") or "")


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8005))
    app.run(host="0.0.0.0", port=port, debug=True)
