"""Shared MongoDB / Redis helpers and config."""

from __future__ import annotations

import os
from functools import lru_cache
from typing import Any, Optional

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    mongodb_uri: str = "mongodb://localhost:27017"
    mongodb_db: str = "poised"
    redis_url: str = "redis://localhost:6379/0"

    deepgram_api_key: str = ""
    anthropic_api_key: str = ""
    openai_api_key: str = ""

    # Internal service URLs
    asr_service_url: str = "http://localhost:8002"
    deck_ingest_url: str = "http://localhost:8003"
    analysis_service_url: str = "http://localhost:8004"
    report_service_url: str = "http://localhost:8005"
    ingest_gateway_url: str = "http://localhost:8001"
    ingest_gateway_ws_url: str = "ws://localhost:8001"

    # Analysis tunables
    filler_words: str = "um,uh,uhm,like,you know,so,actually,basically,literally,right,okay,well"
    long_pause_ms: int = 1500
    coverage_similarity_threshold: float = 0.45
    tier2_interval_s: float = 8.0
    rolling_window_s: float = 60.0

    # Auth (MVP: shared secret for session tokens)
    session_secret: str = "dev-session-secret-change-me"


@lru_cache
def get_settings() -> Settings:
    return Settings()


_mongo_client: Any = None
_redis_client: Any = None


def get_mongo():
    global _mongo_client
    if _mongo_client is None:
        from pymongo import MongoClient
        import logging

        logger = logging.getLogger("shared.config")
        settings = get_settings()
        try:
            client = MongoClient(settings.mongodb_uri, serverSelectionTimeoutMS=1500)
            client.admin.command('ping')
            _mongo_client = client
        except Exception as err:
            logger.warning(
                "MongoDB at %s is unavailable (%s). Falling back to in-memory mongomock database.",
                settings.mongodb_uri,
                err,
            )
            import mongomock
            _mongo_client = mongomock.MongoClient()
    return _mongo_client[get_settings().mongodb_db]


def get_redis():
    global _redis_client
    if _redis_client is None:
        import redis

        _redis_client = redis.from_url(get_settings().redis_url, decode_responses=True)
    return _redis_client


def mongo_safe(doc: Optional[dict]) -> Optional[dict]:
    """Strip Mongo _id for JSON serialization."""
    if doc is None:
        return None
    out = dict(doc)
    out.pop("_id", None)
    return out
