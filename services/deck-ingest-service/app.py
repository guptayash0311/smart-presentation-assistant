"""Deck Ingest Service — parse PPTX/PDF, embed slides, store in Mongo."""

from __future__ import annotations

import logging
import os
import sys

from flask import Flask, jsonify, request
from flask_cors import CORS

# Allow importing shared package from monorepo root
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from shared.config import get_mongo, get_settings  # noqa: E402
from shared.models.schemas import Deck, DeckUploadResponse, HealthResponse, Slide  # noqa: E402

try:
    from .embeddings import embed_texts  # noqa: E402
    from .parser import parse_deck  # noqa: E402
except ImportError:
    from embeddings import embed_texts  # noqa: E402
    from parser import parse_deck  # noqa: E402

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("deck-ingest")

app = Flask(__name__)
CORS(app)


@app.get("/health")
def health():
    return HealthResponse(service="deck-ingest").model_dump()


@app.post("/decks")
def upload_deck():
    """Accept multipart file upload (PPTX or PDF) and return deck with embeddings."""
    settings = get_settings()
    user_id = request.form.get("user_id") or request.args.get("user_id")
    if not user_id:
        return jsonify({"error": "user_id is required"}), 400

    if "file" not in request.files:
        return jsonify({"error": "file is required"}), 400

    f = request.files["file"]
    filename = f.filename or "deck"
    data = f.read()
    if not data:
        return jsonify({"error": "empty file"}), 400

    try:
        parsed = parse_deck(filename, data)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except Exception as e:
        logger.exception("parse failed")
        return jsonify({"error": f"parse failed: {e}"}), 500

    if not parsed:
        return jsonify({"error": "no extractable text found in deck"}), 400

    texts = [f"{s['title']}. {s['text']}".strip() for s in parsed]
    try:
        vectors = embed_texts(texts)
    except Exception as e:
        logger.exception("embedding failed")
        return jsonify({"error": f"embedding failed: {e}"}), 500

    slides: list[Slide] = []
    for i, (slide_meta, vec) in enumerate(zip(parsed, vectors), start=1):
        summary = slide_meta["title"] or (slide_meta["text"][:120] + "…")
        slides.append(
            Slide(
                slide_number=i,
                topic_summary=summary.strip() or f"Slide {i}",
                text=slide_meta["text"],
                embedding=vec,
            )
        )

    deck = Deck(user_id=user_id, filename=filename, slides=slides)
    db = get_mongo()
    db.decks.insert_one(deck.model_dump())

    preview = [
        {"slide_number": s.slide_number, "topic_summary": s.topic_summary}
        for s in slides
    ]
    resp = DeckUploadResponse(
        deck_id=deck.deck_id,
        filename=filename,
        slide_count=len(slides),
        slides=preview,
    )
    logger.info("ingested deck %s (%d slides) for user %s", deck.deck_id, len(slides), user_id)
    return jsonify(resp.model_dump()), 201


@app.get("/decks/<deck_id>")
def get_deck(deck_id: str):
    db = get_mongo()
    include_embeddings = request.args.get("embeddings", "false").lower() == "true"
    doc = db.decks.find_one({"deck_id": deck_id}, {"_id": 0})
    if not doc:
        return jsonify({"error": "not found"}), 404
    if not include_embeddings:
        for s in doc.get("slides", []):
            s.pop("embedding", None)
    return jsonify(doc)


@app.get("/decks")
def list_decks():
    user_id = request.args.get("user_id")
    if not user_id:
        return jsonify({"error": "user_id is required"}), 400
    db = get_mongo()
    cursor = db.decks.find(
        {"user_id": user_id},
        {"_id": 0, "slides.embedding": 0, "slides.text": 0},
    ).sort("created_at", -1)
    return jsonify(list(cursor))


@app.delete("/decks/<deck_id>")
def delete_deck(deck_id: str):
    db = get_mongo()
    result = db.decks.delete_one({"deck_id": deck_id})
    if result.deleted_count == 0:
        return jsonify({"error": "not found"}), 404
    return jsonify({"ok": True})


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8003))
    app.run(host="0.0.0.0", port=port, debug=True)
