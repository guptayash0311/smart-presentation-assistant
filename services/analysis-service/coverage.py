"""Slide coverage matching via embedding cosine similarity."""

from __future__ import annotations

from typing import Any

from shared.config import Settings
from shared.embeddings import cosine_similarity, embed_texts


def match_coverage(
    text: str,
    slides: list[dict[str, Any]],
    settings: Settings,
) -> dict[str, Any]:
    if not text.strip() or not slides:
        return {"slide_number": None, "similarity": 0.0, "flag": None}

    query_vec = embed_texts([text])[0]
    best_n = None
    best_sim = -1.0
    for slide in slides:
        emb = slide.get("embedding") or []
        if not emb:
            continue
        sim = cosine_similarity(query_vec, emb)
        if sim > best_sim:
            best_sim = sim
            best_n = slide.get("slide_number")

    flag = None
    if best_sim < settings.coverage_similarity_threshold:
        flag = "off_topic"

    return {
        "slide_number": best_n,
        "similarity": round(best_sim, 3),
        "flag": flag,
    }


def update_coverage_map(
    coverage_map: dict[str, dict],
    match: dict[str, Any],
    duration_s: float,
    settings: Settings,
) -> None:
    slide_n = match.get("slide_number")
    sim = match.get("similarity") or 0.0
    if match.get("flag") == "off_topic":
        if slide_n is not None:
            key = str(slide_n)
            if key in coverage_map:
                coverage_map[key]["off_topic_flags"] += 1
        return

    if slide_n is None:
        return
    key = str(slide_n)
    if key not in coverage_map:
        coverage_map[key] = {
            "covered": False,
            "time_spent_s": 0.0,
            "max_similarity": 0.0,
            "off_topic_flags": 0,
        }
    entry = coverage_map[key]
    entry["time_spent_s"] = round(entry["time_spent_s"] + duration_s, 2)
    entry["max_similarity"] = max(entry["max_similarity"], sim)
    if entry["max_similarity"] >= settings.coverage_similarity_threshold:
        entry["covered"] = True
