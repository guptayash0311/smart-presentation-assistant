"""Tier 2 — LLM clarity / confidence / energy on a rolling transcript window."""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from shared.config import Settings

logger = logging.getLogger("analysis.tier2")

_HEDGE_RE = re.compile(
    r"\b(maybe|perhaps|i think|i guess|sort of|kind of|hopefully|possibly|might|could be)\b",
    re.I,
)
_ASSERT_RE = re.compile(
    r"\b(we will|we are|definitely|clearly|exactly|specifically|the result is|in short)\b",
    re.I,
)


def compute_tier2(segments: list[dict[str, Any]], settings: Settings) -> dict[str, float]:
    window_ms = int(settings.rolling_window_s * 1000)
    end = segments[-1].get("end_ms", 0)
    window = [s for s in segments if s.get("end_ms", 0) >= end - window_ms]
    text = " ".join(s.get("text", "") for s in window).strip()
    if not text:
        return {"clarity": 0.5, "confidence": 0.5, "energy": 0.5}

    if settings.anthropic_api_key:
        try:
            return _claude_score(text, settings.anthropic_api_key)
        except Exception:
            logger.exception("Claude Tier2 failed; using heuristic")

    return _heuristic_score(text)


def _claude_score(text: str, api_key: str) -> dict[str, float]:
    import anthropic

    client = anthropic.Anthropic(api_key=api_key)
    prompt = (
        "You are a communication coach scoring spoken delivery from a transcript excerpt.\n"
        "Return ONLY JSON with keys clarity, confidence, energy — each a float 0..1.\n"
        "clarity = concise, easy to follow; confidence = assertive vs hedging; "
        "energy = lively engagement vs flat.\n\n"
        f"Transcript:\n{text[:3000]}"
    )
    msg = client.messages.create(
        model="claude-3-5-haiku-latest",
        max_tokens=120,
        messages=[{"role": "user", "content": prompt}],
    )
    raw = msg.content[0].text.strip()
    # Strip markdown fences if present
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.S)
    data = json.loads(raw)
    return {
        "clarity": _clamp(float(data.get("clarity", 0.5))),
        "confidence": _clamp(float(data.get("confidence", 0.5))),
        "energy": _clamp(float(data.get("energy", 0.5))),
    }


def _heuristic_score(text: str) -> dict[str, float]:
    words = re.findall(r"[A-Za-z']+", text)
    n = max(len(words), 1)
    hedges = len(_HEDGE_RE.findall(text))
    asserts = len(_ASSERT_RE.findall(text))
    avg_len = sum(len(w) for w in words) / n
    # Clarity: prefer moderate word length, fewer hedges
    clarity = _clamp(0.55 + (asserts - hedges) * 0.04 + (avg_len - 4.5) * 0.02)
    confidence = _clamp(0.5 + (asserts - hedges * 1.5) * 0.05)
    # Energy proxy: exclamation / question density + longer utterances
    bangs = text.count("!") + text.count("?")
    energy = _clamp(0.45 + bangs * 0.05 + min(len(text) / 800.0, 0.25))
    return {
        "clarity": round(clarity, 2),
        "confidence": round(confidence, 2),
        "energy": round(energy, 2),
    }


def _clamp(v: float) -> float:
    return max(0.0, min(1.0, v))
