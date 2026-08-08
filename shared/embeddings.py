"""Embedding helpers shared by deck-ingest and analysis."""

from __future__ import annotations

import hashlib
import logging
import math
import re
from typing import Sequence

from shared.config import get_settings

logger = logging.getLogger("shared.embeddings")

DIM = 384
_TOKEN_RE = re.compile(r"[a-z0-9]+")


def embed_texts(texts: Sequence[str]) -> list[list[float]]:
    settings = get_settings()
    if settings.openai_api_key:
        try:
            return _openai_embed(list(texts), settings.openai_api_key)
        except Exception:
            logger.exception("OpenAI embeddings failed; falling back to local")
    return [_local_embed(t) for t in texts]


def cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)


def _openai_embed(texts: list[str], api_key: str) -> list[list[float]]:
    from openai import OpenAI

    client = OpenAI(api_key=api_key)
    out: list[list[float]] = []
    batch_size = 64
    for i in range(0, len(texts), batch_size):
        batch = texts[i : i + batch_size]
        resp = client.embeddings.create(
            model="text-embedding-3-small",
            input=batch,
            dimensions=DIM,
        )
        ordered = sorted(resp.data, key=lambda d: d.index)
        out.extend([d.embedding for d in ordered])
    return out


def _local_embed(text: str) -> list[float]:
    vec = [0.0] * DIM
    tokens = _TOKEN_RE.findall(text.lower())
    if not tokens:
        return vec
    for tok in tokens:
        h = hashlib.sha256(tok.encode()).digest()
        idx = int.from_bytes(h[:4], "big") % DIM
        sign = 1.0 if h[4] % 2 == 0 else -1.0
        vec[idx] += sign
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]
