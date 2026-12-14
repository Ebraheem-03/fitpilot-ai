"""System health for platform admins (FR-13, M5 S6). Mirror of
packages/exercise-contracts/src/system-health.ts; the zod schema is the source of truth and
tests/test_system_health_contract_parity.py fails when the two drift.

Aggregates only: no member, request or gym ids, no names, no message or plan text.
"""

from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints

from app.schemas.session import ExerciseId, TrackingDegradedReason

# SYSTEM_HEALTH_LIMITS in system-health.ts
MAX_ROUTES = 200
MAX_EXERCISES = 100
TRACKING_REASON_COUNT = 7

RouteTemplate = Annotated[
    str, StringConstraints(pattern=r"^(unmatched|\/[A-Za-z0-9_\-/{}.]*)$", max_length=200)
]
Slug = Annotated[str, StringConstraints(pattern=r"^[a-z0-9_]{1,48}$", max_length=48)]
CounterName = Annotated[
    str, StringConstraints(pattern=r"^[a-z0-9_]+(\.[a-z0-9_]+)*$", max_length=64)
]
Count = Annotated[int, Field(ge=0)]
Ms = Annotated[float, Field(ge=0)]
Usd = Annotated[float, Field(ge=0)]
Share = Annotated[float, Field(ge=0, le=1)]

HttpMethodLabel = Literal["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "OTHER"]
NotReadyReason = Literal["database_unreachable", "migrations_not_at_head"]  # readiness.py
LlmFeature = Literal["plans", "nutrition", "coach", "other"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class HttpRouteStats(_Strict):
    method: HttpMethodLabel
    route: RouteTemplate
    requests: Count
    client_errors: Count
    server_errors: Count
    p50_ms: Ms | None
    p95_ms: Ms | None


class HttpStats(_Strict):
    requests: Count
    client_errors: Count
    server_errors: Count
    p50_ms: Ms | None
    p95_ms: Ms | None
    routes: list[HttpRouteStats] = Field(max_length=MAX_ROUTES)


class LlmFeatureStats(_Strict):
    feature: LlmFeature
    calls: Count
    failures: Count
    failures_by_code: dict[Slug, Count]
    p50_ms: Ms | None
    p95_ms: Ms | None
    tokens_in: Count
    tokens_out: Count
    billed_cost_usd: Usd
    estimated_cost_usd: Usd


class LlmStats(_Strict):
    calls: Count
    failures: Count
    failures_by_code: dict[Slug, Count]
    p50_ms: Ms | None
    p95_ms: Ms | None
    tokens_in: Count
    tokens_out: Count
    billed_cost_usd: Usd
    estimated_cost_usd: Usd
    features: list[LlmFeatureStats] = Field(max_length=4)


class TrackingReasonStats(_Strict):
    reason: TrackingDegradedReason
    spans: Count
    duration_ms: Count


class TrackingExerciseStats(_Strict):
    exercise_id: ExerciseId
    sessions_using_camera: Count
    sessions_with_unreliable_tracking: Count
    unreliable_share: Share | None
    tracking_degraded_ms: Count
    avg_tracking_confidence: Share | None


class TrackingStats(_Strict):
    window_days: int = Field(ge=1, le=31)
    since: AwareDatetime
    sessions_completed: Count
    sessions_using_camera: Count
    sessions_with_unreliable_tracking: Count
    unreliable_share: Share | None
    reasons: list[TrackingReasonStats] = Field(max_length=TRACKING_REASON_COUNT)
    exercises: list[TrackingExerciseStats] = Field(max_length=MAX_EXERCISES)


class ServiceInfo(_Strict):
    name: Literal["fitpilot-api"]
    version: str = Field(max_length=32)
    env: str = Field(max_length=32)


class Readiness(_Strict):
    status: Literal["ready", "not_ready"]
    reason: NotReadyReason | None


class WindowInfo(_Strict):
    minutes: int = Field(ge=1, le=1440)
    bucket_seconds: int = Field(ge=1)


class HttpSection(_Strict):
    window: HttpStats
    since_start: HttpStats


class LlmSection(_Strict):
    window: LlmStats
    since_start: LlmStats


class PrivacyCounts(_Strict):
    window_s: int = Field(ge=1)
    last_window_counts: dict[CounterName, Count]


class SystemHealth(_Strict):
    service: ServiceInfo
    generated_at: AwareDatetime
    started_at: AwareDatetime
    uptime_s: float = Field(ge=0)
    readiness: Readiness
    window: WindowInfo
    http: HttpSection
    llm: LlmSection
    tracking: TrackingStats
    privacy: PrivacyCounts
