"""Pydantic response schemas for the OtelMind API."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict

# ── Traces ──────────────────────────────────────────────────────────────


class TraceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    trace_id: str
    service_name: str
    status: str
    start_time: datetime
    end_time: datetime | None = None
    duration_ms: float | None = None
    metadata_: dict[str, Any] | None = None
    created_at: datetime


class TraceDetailResponse(TraceResponse):
    spans: list[SpanResponse] = []


# ── Spans ───────────────────────────────────────────────────────────────


class SpanResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    span_id: str
    trace_id: str
    parent_span_id: str | None = None
    name: str
    kind: str
    status_code: str
    start_time: datetime
    end_time: datetime | None = None
    duration_ms: float | None = None
    attributes: dict[str, Any] | None = None
    inputs: dict[str, Any] | None = None
    outputs: dict[str, Any] | None = None
    error_message: str | None = None
    created_at: datetime


# ── Failures ────────────────────────────────────────────────────────────


class FailureResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    trace_id: str
    failure_type: str
    confidence: float
    evidence: dict[str, Any] | None = None
    detection_method: str
    created_at: datetime


# ── Metrics ─────────────────────────────────────────────────────────────


class MetricsResponse(BaseModel):
    total_traces: int
    total_spans: int
    total_failures: int
    total_tool_errors: int
    avg_trace_duration_ms: float
    total_tokens_consumed: int


# ── Dashboard ───────────────────────────────────────────────────────────


class FailureBreakdown(BaseModel):
    failure_type: str
    count: int


class RemediationBreakdown(BaseModel):
    action_type: str
    total: int
    successful: int
    success_rate: float


class DashboardStatsResponse(BaseModel):
    total_traces: int
    total_spans: int
    total_failures: int
    failure_rate: float
    avg_trace_duration_ms: float
    total_tokens_consumed: int
    failures_by_type: list[FailureBreakdown]
    remediation_stats: list[RemediationBreakdown]


# ── Span Ingestion ──────────────────────────────────────────────────────


class SpanIngestRequest(BaseModel):
    span_id: str
    trace_id: str
    name: str
    start_time: str
    end_time: str | None = None
    parent_span_id: str | None = None
    kind: str = "INTERNAL"
    status_code: str = "OK"
    duration_ms: float | None = None
    attributes: dict[str, Any] | None = None
    inputs: Any | None = None
    outputs: Any | None = None
    error_message: str | None = None


class IngestResponse(BaseModel):
    ingested: int
    status: str = "ok"


# ── Health ──────────────────────────────────────────────────────────────


class HealthResponse(BaseModel):
    status: str = "healthy"
    service: str = "otelmind-api"
    database: str = "connected"
    version: str
    database_error: str | None = None


# ── Dashboard / list envelopes (Next.js UI) ─────────────────────────────


class TraceListItem(BaseModel):
    trace_id: str
    service_name: str
    status: str
    duration_ms: float
    created_at: datetime
    span_count: int | None = None
    model: str | None = None


class TracesListResponse(BaseModel):
    items: list[TraceListItem]
    total: int
    next_cursor: str | None = None
    prev_cursor: str | None = None


class FailureListItem(BaseModel):
    id: str
    trace_id: str
    failure_type: str
    confidence: float
    detection_method: str
    timestamp: datetime
    service_name: str | None = None
    error_message: str | None = None


class FailuresListResponse(BaseModel):
    items: list[FailureListItem]
    total: int
    next_cursor: str | None = None
    prev_cursor: str | None = None


class CostBreakdownItemPublic(BaseModel):
    model: str
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    estimated_cost: float
    trace_count: int = 0


class CostBreakdownResponsePublic(BaseModel):
    items: list[CostBreakdownItemPublic]
    total_cost: float
    period_start: str
    period_end: str
    daily_spend: list[dict[str, float | str]]


class DashboardStatsPublic(BaseModel):
    total_traces: int
    total_failures: int
    failure_rate: float
    avg_duration_ms: float
    total_cost_usd: float
    active_services: int
    failures_by_type: dict[str, int]
    traces_by_status: dict[str, int]


class AlertRulePublic(BaseModel):
    id: str
    failure_type: str
    threshold: float
    channels: list[str]
    enabled: bool
    created_at: datetime


class AlertRulesResponsePublic(BaseModel):
    items: list[AlertRulePublic]


class AlertRuleCreateRequest(BaseModel):
    failure_type: str
    threshold: float = 0.7
    channels: list[str]  # channel type names (slack, pagerduty, email, webhook)
    enabled: bool = True


class AlertRuleUpdateRequest(BaseModel):
    enabled: bool | None = None
    threshold: float | None = None
    channels: list[str] | None = None


class AlertChannelPublic(BaseModel):
    id: str
    name: str
    channel_type: str  # slack | pagerduty | email | webhook
    config: dict[str, Any]
    is_active: bool
    created_at: datetime


class AlertChannelsResponse(BaseModel):
    items: list[AlertChannelPublic]


class AlertChannelCreateRequest(BaseModel):
    name: str
    channel_type: str  # slack | pagerduty | email | webhook
    config: dict[
        str, Any
    ]  # e.g. {"webhook_url": "..."} or {"routing_key": "..."} or {"to": ["..."]}
    is_active: bool = True


class AlertChannelUpdateRequest(BaseModel):
    name: str | None = None
    config: dict[str, Any] | None = None
    is_active: bool | None = None


class EvalRunPublic(BaseModel):
    id: str
    name: str
    baseline: str | None = None
    candidate: str | None = None
    dataset: str | None = None
    status: str
    scores: dict[str, float] | None = None
    passed: bool | None = None
    regression_count: int = 0
    improvement_count: int = 0
    case_count: int = 0
    created_at: datetime
    completed_at: datetime | None = None


class EvalRunsListResponse(BaseModel):
    items: list[EvalRunPublic]
    total: int


class EvalCaseInput(BaseModel):
    id: str
    question: str
    expected: str = ""
    actual: str = ""
    context: str = ""


class EvalRunCreateRequest(BaseModel):
    name: str
    baseline: str | None = None
    candidate: str | None = None
    dataset: str | None = None
    # If provided, the eval worker will run run_regression() against
    # these cases and write scores back to the same row. If omitted, the
    # run is recorded as an empty receipt for CI to fill in later.
    baseline_cases: list[EvalCaseInput] | None = None
    candidate_cases: list[EvalCaseInput] | None = None


class QualityDimension(BaseModel):
    dimension: str
    mean_score: float
    sample_count: int


class QualityKpiResponse(BaseModel):
    window_hours: int
    scored_traces: int
    dimensions: list[QualityDimension]
    daily_trend: list[dict[str, float | str]]


# ── Multi-agent group runs ──────────────────────────────────────────────


class GroupRunCreate(BaseModel):
    problem: str
    context: str = ""
    roles: list[dict[str, Any]]  # [{name, system_prompt, model?, max_tokens?, temperature?}]
    protocol: str = "round_robin"  # round_robin, debate, blackboard, consensus, delegation
    max_rounds: int = 5
    expected_output: str | None = None
    budget_usd: float | None = None


class GroupRunSummary(BaseModel):
    id: str
    problem: str
    protocol: str
    status: str
    rounds_completed: int
    total_tokens: int
    total_cost_usd: float
    created_at: datetime
    completed_at: datetime | None = None


class GroupRunResponse(GroupRunSummary):
    pass


class GroupRunDetail(GroupRunSummary):
    roles: list[dict[str, Any]]
    result: dict[str, Any] | None = None
    metrics: dict[str, Any] | None = None
    messages: list[dict[str, Any]] = []


class GroupMessageResponse(BaseModel):
    sender_id: str
    sender_role: str
    recipient_id: str | None = None
    content: str
    round_number: int
    token_usage: dict[str, int] | None = None
    created_at: datetime


class GroupRunsListResponse(BaseModel):
    items: list[GroupRunSummary]
    total: int


class ProtocolRecommendationRequest(BaseModel):
    problem: str
    top_k: int = 5
    min_similarity: float = 0.1


class ProtocolRecommendationResponse(BaseModel):
    recommended: str
    reason: str
    per_protocol: list[dict[str, Any]]
    neighbours: list[dict[str, Any]]


# ── Judge calibration ─────────────────────────────────────────────────


class CalibrationCaseInput(BaseModel):
    id: str
    question: str
    expected: str = ""
    actual: str
    context: str = ""


class CalibrationLabelInput(BaseModel):
    case_id: str
    dimension: str
    score: float  # normalized 0-1
    annotator_id: str | None = None


class CalibrationCreate(BaseModel):
    test_cases: list[CalibrationCaseInput]
    human_labels: list[CalibrationLabelInput]
    dimensions: list[str] | None = None


class CalibrationSummary(BaseModel):
    id: int
    judge_model: str
    cohens_kappa: float | None = None
    agreement_rate: float | None = None
    bias: float | None = None
    case_count: int
    created_at: datetime


class CalibrationDetail(CalibrationSummary):
    per_dimension: dict[str, Any] | None = None
    calibration_curve: list[dict[str, Any]] | None = None


class CalibrationResponse(CalibrationDetail):
    pass


class CalibrationsListResponse(BaseModel):
    items: list[CalibrationSummary]
    total: int


# ── Score overrides (human-in-the-loop feedback) ────────────────────────


class ScoreOverrideRequest(BaseModel):
    """Submit a reviewer correction of a judge score on one dimension."""

    dimension: str  # faithfulness | relevance | coherence | safety | tool_use_accuracy
    judge_score: float
    human_score: float
    note: str | None = None


class ScoreOverridePublic(BaseModel):
    id: str
    trace_id: str
    dimension: str
    judge_score: float
    human_score: float
    delta: float
    note: str | None
    created_at: datetime


class OverrideStatsResponse(BaseModel):
    """Aggregate stats used to fill the resume / dashboard claims.

    window_days: lookback window for "per week" / "% override" figures.
    """

    window_days: int
    total_traces_in_window: int
    total_overrides_in_window: int
    overrides_per_week: float
    override_rate_pct: float            # overrides / scored-traces × 100
    mean_abs_delta: float               # how far off the judge is on average
    by_dimension: dict[str, dict[str, float]]   # dim → {n, mean_abs_delta}
    applied_overrides: int              # rows already used to retrain judge
    unapplied_overrides: int            # queue for next retrain
