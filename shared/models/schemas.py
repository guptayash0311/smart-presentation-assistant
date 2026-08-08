"""Shared Pydantic schemas for Poised-clone microservices."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional
from uuid import uuid4

from pydantic import BaseModel, Field


def _id() -> str:
    return str(uuid4())


# ---------------------------------------------------------------------------
# Core entities
# ---------------------------------------------------------------------------


class LongitudinalProfile(BaseModel):
    filler_rate_trend: list[float] = Field(default_factory=list)
    clarity_trend: list[float] = Field(default_factory=list)
    wpm_trend: list[float] = Field(default_factory=list)
    energy_trend: list[float] = Field(default_factory=list)
    confidence_trend: list[float] = Field(default_factory=list)
    engagement_trend: list[float] = Field(default_factory=list)
    session_count: int = 0


class User(BaseModel):
    user_id: str = Field(default_factory=_id)
    email: str
    created_at: datetime = Field(default_factory=datetime.utcnow)
    goals: list[str] = Field(default_factory=list)
    longitudinal_profile: LongitudinalProfile = Field(
        default_factory=LongitudinalProfile
    )


class Slide(BaseModel):
    slide_number: int
    topic_summary: str
    text: str = ""
    embedding: list[float] = Field(default_factory=list)


class Deck(BaseModel):
    deck_id: str = Field(default_factory=_id)
    user_id: str
    filename: str
    slides: list[Slide] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=datetime.utcnow)


class TranscriptSegment(BaseModel):
    text: str
    start_ms: int
    end_ms: int
    is_final: bool = True


class CoverageEntry(BaseModel):
    covered: bool = False
    time_spent_s: float = 0.0
    max_similarity: float = 0.0
    off_topic_flags: int = 0


class LiveMetricSnapshot(BaseModel):
    t: float
    fillers_per_min: float = 0.0
    wpm: float = 0.0
    pause_count: int = 0
    clarity: Optional[float] = None
    confidence: Optional[float] = None
    energy: Optional[float] = None
    current_slide_match: Optional[int] = None
    flag: Optional[str] = None


class Session(BaseModel):
    session_id: str = Field(default_factory=_id)
    user_id: str
    deck_id: Optional[str] = None
    started_at: datetime = Field(default_factory=datetime.utcnow)
    ended_at: Optional[datetime] = None
    transcript: list[TranscriptSegment] = Field(default_factory=list)
    live_metrics: list[LiveMetricSnapshot] = Field(default_factory=list)
    coverage_map: dict[str, CoverageEntry] = Field(default_factory=dict)


class SessionScores(BaseModel):
    engagement: float = 0.0
    energy: float = 0.0
    pacing: float = 0.0
    filler_score: float = 0.0
    clarity: float = 0.0
    confidence: float = 0.0


class CoverageSummary(BaseModel):
    slides_fully_covered: list[int] = Field(default_factory=list)
    slides_partially_covered: list[int] = Field(default_factory=list)
    slides_skipped: list[int] = Field(default_factory=list)
    off_topic_seconds: float = 0.0
    coverage_pct: float = 0.0


class TrendDeltas(BaseModel):
    filler_rate_delta_pct: Optional[float] = None
    clarity_delta_pct: Optional[float] = None
    wpm_delta_pct: Optional[float] = None
    energy_delta_pct: Optional[float] = None
    message: Optional[str] = None


class Report(BaseModel):
    report_id: str = Field(default_factory=_id)
    session_id: str
    user_id: str
    scores: SessionScores = Field(default_factory=SessionScores)
    coverage_summary: Optional[CoverageSummary] = None
    tips: list[str] = Field(default_factory=list)
    summary: str = ""
    trend_deltas: TrendDeltas = Field(default_factory=TrendDeltas)
    created_at: datetime = Field(default_factory=datetime.utcnow)


# ---------------------------------------------------------------------------
# Wire / event schemas
# ---------------------------------------------------------------------------


class LiveScoreEvent(BaseModel):
    type: str = "live_score"
    t: float
    fillers_per_min: float = 0.0
    wpm: float = 0.0
    pause_count: int = 0
    clarity: Optional[float] = None
    confidence: Optional[float] = None
    energy: Optional[float] = None
    current_slide_match: Optional[int] = None
    flag: Optional[str] = None
    tier: str = "tier1"  # "tier1" | "tier2"


class TranscriptEvent(BaseModel):
    type: str = "transcript"
    text: str
    start_ms: int
    end_ms: int
    is_final: bool = True


class SessionStartRequest(BaseModel):
    user_id: str
    deck_id: Optional[str] = None
    meeting_url: Optional[str] = None


class SessionStartResponse(BaseModel):
    session_id: str
    token: str
    ws_url: str


class DeckUploadResponse(BaseModel):
    deck_id: str
    filename: str
    slide_count: int
    slides: list[dict[str, Any]]


class HealthResponse(BaseModel):
    status: str = "ok"
    service: str
