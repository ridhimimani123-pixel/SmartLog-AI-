"""Pydantic v2 request/response schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field

Role = Literal["admin", "analyst", "viewer"]
Category = Literal[
    "database_error",
    "api_failure",
    "login_failure",
    "payment_issue",
    "security_alert",
    "resource_usage",
    "workflow_error",
    "user_action",
    "unknown_anomaly",
]
Severity = Literal["Low", "Medium", "High", "Critical"]
Level = Literal["INFO", "WARN", "ERROR", "CRITICAL"]


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ------------------------------------------------------------------ auth/users
class RegisterIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=72)
    full_name: str = Field(min_length=1, max_length=120)


class LoginIn(BaseModel):
    email: EmailStr
    password: str


class RefreshIn(BaseModel):
    refresh_token: str


class TokenOut(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int
    user: "UserOut"


class UserOut(ORMModel):
    id: int
    email: str
    full_name: str
    role: Role
    is_active: bool
    avatar_color: str | None = None
    created_at: datetime
    last_login_at: datetime | None = None


class UserPatch(BaseModel):
    full_name: str | None = Field(default=None, max_length=120)
    role: Role | None = None
    is_active: bool | None = None


# ----------------------------------------------------------------------- logs
class ClassifyIn(BaseModel):
    text: str = Field(min_length=1, max_length=8000)
    # None means auto-detect from the line (see infer_level); was "ERROR" before.
    level: Level | None = None
    system: str | None = Field(default=None, max_length=24)
    persist: bool = True


class ClassifyOut(BaseModel):
    log_id: int | None = None
    prediction_id: int | None = None
    result: dict[str, Any]


class LogOut(BaseModel):
    id: int
    ts: datetime
    system: str | None
    service: str
    host: str | None
    level: str
    raw_text: str
    normalized_text: str
    source: str
    category: str | None = None
    severity: str | None = None
    confidence: float | None = None
    band: str | None = None
    stage_used: str | None = None
    abstained: bool | None = None


class LogDetail(LogOut):
    prediction: dict[str, Any] | None = None
    masked: dict[str, Any] = Field(default_factory=dict)


# ------------------------------------------------------------------ incidents
class IncidentPatch(BaseModel):
    status: Literal["open", "investigating", "resolved"] | None = None
    assignee_id: int | None = None
    root_cause: str | None = None


class CommentIn(BaseModel):
    body: str = Field(min_length=1, max_length=4000)


class FeedbackIn(BaseModel):
    log_id: int | None = None
    incident_id: int | None = None
    action: Literal["confirm", "correct"]
    corrected_category: Category | None = None
    corrected_severity: Severity | None = None
    note: str | None = Field(default=None, max_length=2000)


# ---------------------------------------------------------------------- rules
class RuleIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str | None = None
    enabled: bool = True
    condition: dict[str, Any]
    channels: list[Literal["email", "slack", "pagerduty"]] = Field(default_factory=lambda: ["email"])


class RulePatch(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    description: str | None = None
    enabled: bool | None = None
    condition: dict[str, Any] | None = None
    channels: list[Literal["email", "slack", "pagerduty"]] | None = None


# ----------------------------------------------------------------- anomalies
class ReclusterIn(BaseModel):
    eps: float | None = Field(default=None, gt=0.0, le=2.0)
    min_samples: int | None = Field(default=None, ge=2, le=100)


class ClusterLabelIn(BaseModel):
    category: Category
    name: str | None = Field(default=None, max_length=120)


# --------------------------------------------------------------------- chat
class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    session_id: int | None = None


# ---------------------------------------------------------------- simulator
class BurstIn(BaseModel):
    scenario: Literal["db_outage", "brute_force", "payment_failure"] = "db_outage"
    count: int = Field(default=12, ge=3, le=60)


class SimulatorStartIn(BaseModel):
    interval_seconds: float | None = Field(default=None, gt=0.05, le=30.0)


class SettingsUpdateIn(BaseModel):
    values: dict[str, Any]


TokenOut.model_rebuild()
