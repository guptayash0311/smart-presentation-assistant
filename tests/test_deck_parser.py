"""Smoke test for PPTX parsing."""

from __future__ import annotations

import io
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "services", "deck-ingest-service"))

from parser import parse_deck


def test_parse_pptx_roundtrip():
    from pptx import Presentation
    from pptx.util import Inches, Pt

    prs = Presentation()
    slide_layout = prs.slide_layouts[1]
    slide = prs.slides.add_slide(slide_layout)
    slide.shapes.title.text = "Q3 Roadmap"
    slide.placeholders[1].text = "Ship analytics\nExpand markets"

    buf = io.BytesIO()
    prs.save(buf)
    slides = parse_deck("demo.pptx", buf.getvalue())
    assert len(slides) == 1
    assert "Q3 Roadmap" in slides[0]["title"]
    assert "analytics" in slides[0]["text"].lower()
