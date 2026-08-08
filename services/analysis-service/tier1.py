"""Tier 1 — cheap rule-based metrics: fillers, WPM, pauses."""

from __future__ import annotations

import re
from typing import Any

from shared.config import Settings


def _filler_pattern(settings: Settings) -> re.Pattern:
    words = [w.strip() for w in settings.filler_words.split(",") if w.strip()]
    # Multi-word fillers first via alternation; word-boundary for singles
    escaped = [re.escape(w) for w in sorted(words, key=len, reverse=True)]
    return re.compile(r"\b(?:" + "|".join(escaped) + r")\b", re.IGNORECASE)


def compute_tier1(segments: list[dict[str, Any]], settings: Settings) -> dict[str, Any]:
    if not segments:
        return {"fillers_per_min": 0.0, "wpm": 0.0, "pause_count": 0, "filler_count": 0}

    texts = [s.get("text", "") for s in segments]
    full = " ".join(texts)
    words = re.findall(r"[A-Za-z']+", full)
    word_count = len(words)

    pattern = _filler_pattern(settings)
    filler_count = len(pattern.findall(full))

    start_ms = segments[0].get("start_ms", 0)
    end_ms = segments[-1].get("end_ms", start_ms)
    duration_min = max((end_ms - start_ms) / 60000.0, 1 / 60.0)

    wpm = word_count / duration_min
    fillers_per_min = filler_count / duration_min

    pause_count = 0
    for i in range(1, len(segments)):
        gap = segments[i].get("start_ms", 0) - segments[i - 1].get("end_ms", 0)
        if gap >= settings.long_pause_ms:
            pause_count += 1

    return {
        "fillers_per_min": round(fillers_per_min, 2),
        "wpm": round(wpm, 1),
        "pause_count": pause_count,
        "filler_count": filler_count,
    }
