"""Schemas for POST /api/v1/web/preview and /api/v1/web/ingest (Phase 7a)."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class WebImportIn(BaseModel):
    url: str = Field(min_length=8, max_length=2048)


class WebIngestIn(WebImportIn):
    persist: bool = False


class WebProvenance(BaseModel):
    url: str
    requested_url: str
    fetched_at: datetime
    content_type: str
    robots_allowed: bool


class WebPreviewOut(WebProvenance):
    line_count: int
    lines: list[str]


class WebItem(BaseModel):
    log_id: int | None = None
    raw_text: str
    #: ``None`` when the line declared no level (never defaulted to INFO).
    level: str | None = None
    category: str
    severity: str
    confidence: float
    band: str
    abstained: bool


class WebIncidentOut(BaseModel):
    id: int
    code: str
    title: str
    severity: str
    category: str
    log_count: int


class WebSummary(BaseModel):
    categories: dict[str, int]
    severities: dict[str, int]
    bands: dict[str, int]
    abstained: int
    avg_confidence: float
    duration_seconds: float


class WebIngestOut(WebProvenance):
    #: One id per ingest request; also stored on every log row.
    batch_id: int | None = None
    line_count: int
    rows_total: int
    rows_ok: int
    rows_failed: int
    persisted: bool
    summary: WebSummary
    abstained: int
    incidents: list[WebIncidentOut]
    items: list[WebItem]
