"""Extract per-slide text from PPTX and PDF decks."""

from __future__ import annotations

import io
from typing import Any


def parse_deck(filename: str, data: bytes) -> list[dict[str, Any]]:
    lower = filename.lower()
    if lower.endswith(".pptx"):
        return _parse_pptx(data)
    if lower.endswith(".pdf"):
        return _parse_pdf(data)
    raise ValueError("unsupported format — upload a .pptx or .pdf file")


def _parse_pptx(data: bytes) -> list[dict[str, Any]]:
    from pptx import Presentation
    from pptx.enum.shapes import MSO_SHAPE_TYPE

    prs = Presentation(io.BytesIO(data))
    slides: list[dict[str, Any]] = []

    for slide in prs.slides:
        texts: list[str] = []
        title = ""

        if slide.shapes.title and slide.shapes.title.has_text_frame:
            title = slide.shapes.title.text_frame.text.strip()

        for shape in slide.shapes:
            if shape.has_text_frame:
                for para in shape.text_frame.paragraphs:
                    line = "".join(run.text for run in para.runs).strip()
                    if line and line != title:
                        texts.append(line)
            if shape.shape_type == MSO_SHAPE_TYPE.TABLE:
                table = shape.table
                for row in table.rows:
                    cells = [c.text.strip() for c in row.cells if c.text.strip()]
                    if cells:
                        texts.append(" | ".join(cells))

        # notes
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame:
            notes = slide.notes_slide.notes_text_frame.text.strip()
            if notes:
                texts.append(f"[notes] {notes}")

        body = "\n".join(texts).strip()
        if title or body:
            slides.append({"title": title, "text": body})

    return slides


def _parse_pdf(data: bytes) -> list[dict[str, Any]]:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    slides: list[dict[str, Any]] = []

    for page in reader.pages:
        raw = (page.extract_text() or "").strip()
        if not raw:
            continue
        lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
        title = lines[0] if lines else ""
        body = "\n".join(lines[1:]) if len(lines) > 1 else raw
        slides.append({"title": title, "text": body})

    return slides
