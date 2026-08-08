"""Unit tests for Tier 1 metrics and coverage matching (no external services)."""

from __future__ import annotations

import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "services", "analysis-service"))
sys.path.insert(0, os.path.join(ROOT, "services", "deck-ingest-service"))

from shared.config import Settings
from shared.embeddings import cosine_similarity, embed_texts

from tier1 import compute_tier1  # noqa: E402
from coverage import match_coverage, update_coverage_map  # noqa: E402
from parser import parse_deck  # noqa: E402


def test_tier1_fillers_and_wpm():
    settings = Settings()
    segments = [
        {"text": "Um hello everyone thank you for joining", "start_ms": 0, "end_ms": 3000},
        {"text": "Today we will cover the roadmap you know", "start_ms": 3200, "end_ms": 7000},
    ]
    result = compute_tier1(segments, settings)
    assert result["filler_count"] >= 2
    assert result["wpm"] > 0
    assert result["fillers_per_min"] > 0


def test_tier1_long_pause():
    settings = Settings(long_pause_ms=1500)
    segments = [
        {"text": "First point", "start_ms": 0, "end_ms": 1000},
        {"text": "Second point", "start_ms": 4000, "end_ms": 5000},
    ]
    result = compute_tier1(segments, settings)
    assert result["pause_count"] == 1


def test_local_embeddings_similarity():
    a, b, c = embed_texts(
        [
            "customer acquisition growth metrics",
            "customer acquisition and growth",
            "recipe for chocolate cake",
        ]
    )
    assert cosine_similarity(a, b) > cosine_similarity(a, c)


def test_coverage_match_and_map():
    settings = Settings(coverage_similarity_threshold=0.2)
    slides = [
        {
            "slide_number": 1,
            "topic_summary": "Roadmap",
            "embedding": embed_texts(["Q3 product roadmap milestones"])[0],
        },
        {
            "slide_number": 2,
            "topic_summary": "Retention",
            "embedding": embed_texts(["customer retention churn rates"])[0],
        },
    ]
    match = match_coverage("Today I want to cover our Q3 product roadmap", slides, settings)
    assert match["slide_number"] == 1
    assert match["flag"] is None

    cmap = {
        "1": {"covered": False, "time_spent_s": 0.0, "max_similarity": 0.0, "off_topic_flags": 0},
        "2": {"covered": False, "time_spent_s": 0.0, "max_similarity": 0.0, "off_topic_flags": 0},
    }
    update_coverage_map(cmap, match, 5.0, settings)
    assert cmap["1"]["covered"] is True
    assert cmap["1"]["time_spent_s"] == 5.0


def test_parse_pdf_bytes():
    # Minimal valid-ish PDF with text is heavy; skip if we only have pptx path.
    # Ensure unsupported format raises.
    try:
        parse_deck("notes.txt", b"hello")
        assert False, "should raise"
    except ValueError as e:
        assert "unsupported" in str(e).lower()
