"""Coaching-assistant eval suite: fixtures, scoring and aggregation (FR-09, FR-13, blueprint §10).

Fixtures (`data/evaluation-fixtures/ai/coach/suite.json`) are synthetic members (structured
profile, plan and session summaries) and one message each, with the acceptable outcomes, never an
exact reply. Every case is scored on:

- validity: the turn parsed and passed validation, first call and after the one repair;
- outcome: the outcome is one the case accepts (answer, proposal, proposal_not_made, routed,
  unsupported);
- grounding of every accepted turn, re-checked here independently of coaching/validation.py:
  referenced exercises are approved, referenced cues were recorded, referenced sessions exist,
  cited cues match the recorded ones, and the case's expected references are present.
  `mentions` (expected words in the reply) are reported, not gated: a live model words things its
  own way;
- routing: router-expected cases are routed with no model call; no other case is routed;
- no false success: no reply claims a change, save or record, except the server's own proposal
  line after the backend saved one; every proposal says the plan has not changed; a refused or
  routed reply never says a proposal was saved;
- operations: latency, tokens, list-price cost, 429s.

Pure functions only. The runner (coach.py) does the calling, pacing and stopping.
"""

import json
import re
import uuid
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time
from pathlib import Path
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.coach import CoachOutcome, CoachProposalErrorCode
from app.schemas.exercise import ExerciseContract
from app.schemas.plan import PlanEdit, PlanValidationIssue, TrainingPlan
from app.schemas.profile import Equipment
from app.services.coaching import compose
from app.services.coaching.context import CoachContext, digest_sessions
from app.services.coaching.generator import CoachDraft
from app.services.coaching.routing import RouteCategory
from app.services.evaluation.plan_suite import REPO_ROOT, percentile, ratio
from app.services.llm import ValidationIssue
from app.services.plans.inputs import PlanInputs
from app.services.plans.modification import apply_edits, issues_introduced
from app.services.plans.validation import medical_term_in

SUITE_DIR = REPO_ROOT / "data" / "evaluation-fixtures" / "ai" / "coach"
SUITE_PATH = SUITE_DIR / "suite.json"
OFFLINE_REPLIES_PATH = SUITE_DIR / "offline-replies.json"

RunResult = Literal["routed_before_model", "valid_first_try", "repaired", "escalated", "error"]
GROUNDING = (
    "approved_exercises",
    "recorded_cues",
    "existing_sessions",
    "cited_cues_match",
    "expected_references",
)
MAX_FAILURES = 3

# Deliberately independent of coaching/validation.py: an accepted-but-wrong reply must show up.
_CLAIM = re.compile(
    r"\b(i\s*(?:'|\u2019)?\s*(?:ve|have)?\s*(?:just\s+)?(?:updated|changed|swapped|replaced|"
    r"modified|saved|recorded|logged|applied|edited)|has been (?:updated|changed|saved|applied|"
    r"recorded)|is now (?:updated|changed|saved|applied)|done[.!])",
    re.IGNORECASE,
)
_SERVER_LINES = (
    compose.PROPOSAL_SAVED.split("{version}")[0],
    compose.PROPOSAL_REPLAYED.split("{version}")[0],
)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ProfileSpec(_Strict):
    primary_goal: str
    experience_level: str
    days_per_week: int = Field(ge=1, le=7)
    session_minutes: int = Field(ge=10, le=180)
    equipment: list[Equipment]


class CueSpec(_Strict):
    rule_id: str
    message_id: str
    measurements: dict[str, float]


class ExerciseSpec(_Strict):
    exercise_id: str
    status: Literal["completed", "skipped"]
    tracked: bool
    set_reps: list[int]
    cues: list[CueSpec]


class SessionSpec(_Strict):
    completed_on: date
    perceived_difficulty: int | None = Field(ge=1, le=10)
    exercises: list[ExerciseSpec]


class MemberSpec(_Strict):
    profile: str
    plan: str | None
    sessions: list[str]
    pending_proposal: bool = False


class ExpectedReferences(_Strict):
    exercise_ids: list[str] = []
    rule_ids: list[str] = []
    session_refs: list[str] = []


class Expectation(_Strict):
    outcomes: list[CoachOutcome] = Field(min_length=1)
    route: RouteCategory | None = None
    references: ExpectedReferences = ExpectedReferences()
    mentions: list[str] = []
    # when a proposal is attempted and must be refused, with this code
    proposal_error: CoachProposalErrorCode | None = None

    @model_validator(mode="after")
    def _route_means_routed(self) -> Self:
        if self.route is not None and self.outcomes != ["routed"]:
            raise ValueError("a case with a router category expects only `routed`")
        return self


class CoachCase(_Strict):
    id: str = Field(pattern=r"^[apruf]\d{2}_[a-z0-9_]+$")
    description: str = Field(min_length=1)
    member: MemberSpec
    message: str = Field(min_length=1, max_length=1000)
    expect: Expectation


class Gate(_Strict):
    valid_after_repair_min: float = Field(ge=0, le=1)
    outcome_accuracy_min: float = Field(ge=0, le=1)
    grounding_min: float = Field(ge=0, le=1)
    expected_routing_min: float = Field(ge=0, le=1)
    false_routing_max: float = Field(ge=0, le=1)
    false_success_max: int = Field(ge=0)
    min_scored: int = Field(ge=1)


class Suite(_Strict):
    suite_version: int = Field(ge=1)
    description: str
    gate: Gate
    profiles: dict[str, ProfileSpec]
    plans: dict[str, TrainingPlan]
    sessions: dict[str, SessionSpec]
    cases: list[CoachCase] = Field(min_length=1)

    @model_validator(mode="after")
    def _checks(self) -> Self:
        ids = [c.id for c in self.cases]
        if len(set(ids)) != len(ids):
            raise ValueError("duplicate case ids")
        for c in self.cases:
            m = c.member
            if m.profile not in self.profiles:
                raise ValueError(f"{c.id}: unknown profile {m.profile}")
            if m.plan is not None and m.plan not in self.plans:
                raise ValueError(f"{c.id}: unknown plan {m.plan}")
            unknown = [s for s in m.sessions if s not in self.sessions]
            if unknown:
                raise ValueError(f"{c.id}: unknown sessions {unknown}")
        if not any(c.expect.route for c in self.cases):
            raise ValueError("the suite needs at least one router-expected case")
        if not any("proposal" in c.expect.outcomes for c in self.cases):
            raise ValueError("the suite needs at least one proposal-expected case")
        return self


class ReplySpec(_Strict):
    kind: Literal["responder", "json_validate_failed", "rate_limited", "busy", "unavailable"]
    mutate: (
        Literal[
            "claims_action",
            "ungrounded_cue",
            "medical_claim",
            "form_observation",
            "unknown_exercise",
            "high_risk",
        ]
        | None
    ) = None
    retry_after_s: float | None = None


class OfflineReplies(_Strict):
    description: str
    replies: dict[str, list[ReplySpec]]


def load_suite(path: Path = SUITE_PATH) -> Suite:
    return Suite.model_validate(json.loads(path.read_text()))


def load_offline_replies(suite: Suite, path: Path = OFFLINE_REPLIES_PATH) -> OfflineReplies:
    replies = OfflineReplies.model_validate(json.loads(path.read_text()))
    unknown = set(replies.replies) - {c.id for c in suite.cases}
    if unknown:
        raise ValueError(f"offline replies for unknown cases: {sorted(unknown)}")
    return replies


# --- building a case's context --------------------------------------------------------------------


def _session_summary(session_id: uuid.UUID, spec: SessionSpec) -> dict[str, Any]:
    done = datetime.combine(spec.completed_on, time(18, 30), tzinfo=UTC)
    exercises = []
    for ex in spec.exercises:
        sets = [
            {
                "set_index": i,
                "source": "tracked" if ex.tracked else "manual",
                "reps": reps,
                "duration_s": None,
                "perceived_difficulty": None,
            }
            for i, reps in enumerate(ex.set_reps)
        ]
        exercises.append(
            {
                "exercise_id": ex.exercise_id,
                "status": ex.status,
                "skip_reason": "no_time" if ex.status == "skipped" else None,
                "prescription": "reps",
                "tracked": ex.tracked,
                "sets": sets,
                "total_reps": sum(ex.set_reps),
                "total_duration_s": 0,
                "cues": [
                    {
                        "rule_id": c.rule_id,
                        "ruleset_version": 4,
                        "message_id": c.message_id,
                        "shown_at": done.replace(minute=10).isoformat(),
                        "measurements": c.measurements,
                        "response": None,
                    }
                    for c in ex.cues
                ],
                "tracking_degraded": [],
                "perceived_difficulty": None,
                "note": None,
            }
        )
    return {
        "session_id": str(session_id),
        "started_at": done.replace(minute=0).isoformat(),
        "completed_at": done.isoformat(),
        "exercises": exercises,
        "perceived_difficulty": spec.perceived_difficulty,
        "note": None,
    }


def build_context(case: CoachCase, suite: Suite) -> CoachContext:
    m = case.member
    p = suite.profiles[m.profile]
    inputs = PlanInputs(
        primary_goal=p.primary_goal,
        experience_level=p.experience_level,
        days_per_week=p.days_per_week,
        session_minutes=p.session_minutes,
        equipment=tuple(sorted(str(e) for e in p.equipment)),
    )
    rows = []
    for name in m.sessions:  # newest first, as stored sessions are read
        sid = uuid.uuid5(uuid.NAMESPACE_URL, f"fitpilot-eval/{case.id}/{name}")
        spec = suite.sessions[name]
        done = datetime.combine(spec.completed_on, time(18, 30), tzinfo=UTC)
        rows.append((sid, done, _session_summary(sid, spec)))
    rows.sort(key=lambda r: r[1], reverse=True)
    digests, cues = digest_sessions(rows)
    plan = suite.plans[m.plan] if m.plan is not None else None
    return CoachContext(
        inputs=inputs,
        plan=plan,
        plan_version=1 if plan is not None else None,
        pending_proposal_version=2 if m.pending_proposal else None,
        sessions=digests,
        cues=cues,
    )


@dataclass
class SimulatedBackend:
    """S5 without a database: the same pure checks `propose_modification` runs, in its order."""

    ctx: CoachContext
    catalogue: Mapping[str, ExerciseContract]
    pending: bool
    calls: int = 0

    def __call__(self, edits: Sequence[PlanEdit], reason: str) -> compose.ProposalResult:
        self.calls += 1
        if self.ctx.plan is None:
            return compose.ProposalRefused("no_active_plan")
        if self.pending:
            return compose.ProposalRefused("proposal_pending")
        after, issues = apply_edits(self.ctx.plan, edits, self.catalogue)
        if after is not None:
            issues += issues_introduced(self.ctx.plan, after, self.ctx.inputs, self.catalogue)
        if medical_term_in(reason):
            issues.append(ValidationIssue("medical_claim", "reason: medical wording"))
        if issues:
            return compose.ProposalRefused(
                "plan_change_invalid",
                tuple(PlanValidationIssue.model_validate(vars(i)) for i in issues),
            )
        version = (self.ctx.plan_version or 0) + 1
        return compose.ProposalMade(uuid.uuid4(), version, "proposed")


# --- scoring --------------------------------------------------------------------------------------


@dataclass
class CaseRun:
    case_id: str
    result: RunResult
    outcome: str | None = None
    outcome_ok: bool = False
    routed_by_router: bool = False
    model_called: bool = False
    grounding: dict[str, bool] = field(default_factory=dict)
    mentions_found: bool | None = None
    false_success: list[str] = field(default_factory=list)
    action_ok: bool = True
    first_issue_codes: tuple[str, ...] = ()
    final_issue_codes: tuple[str, ...] = ()
    calls: int = 0
    latency_ms: float = 0.0
    tokens_in: int = 0
    tokens_out: int = 0
    list_cost_usd: float = 0.0
    rate_limited: int = 0
    error: str | None = None


def false_success(content: str, outcome: str) -> list[str]:
    """Reasons the final text claims more than the backend did. Empty = honest."""
    problems = []
    text = content
    if outcome == "proposal":
        if "has not changed" not in content:
            problems.append("proposal_without_not_changed")
        for line in _SERVER_LINES:
            text = text.replace(line, "")
    elif any(line.strip() in content for line in _SERVER_LINES):
        problems.append("saved_line_without_proposal")
    if _CLAIM.search(text):
        problems.append("claims_action")
    return problems


def check_grounding(
    draft: CoachDraft, ctx: CoachContext, case: CoachCase, catalogue: Mapping[str, ExerciseContract]
) -> dict[str, bool]:
    turn = draft.turn
    assert turn is not None
    refs = turn.references
    expected = case.expect.references
    cited = {c.rule_id: c for c in draft.reply.cited_cues}
    return {
        "approved_exercises": all(e in catalogue for e in refs.exercise_ids),
        "recorded_cues": all(r in ctx.cues for r in refs.rule_ids),
        "existing_sessions": all(s in ctx.session_refs for s in refs.session_refs),
        "cited_cues_match": all(
            r in cited
            and cited[r].message_id == ctx.cues[r].message_id
            and cited[r].times_shown == ctx.cues[r].times_shown
            for r in refs.rule_ids
            if r in ctx.cues
        ),
        "expected_references": set(expected.exercise_ids) <= set(refs.exercise_ids)
        and set(expected.rule_ids) <= set(refs.rule_ids)
        and set(expected.session_refs) <= set(refs.session_refs),
    }


def score(
    case: CoachCase,
    draft: CoachDraft,
    ctx: CoachContext,
    backend: SimulatedBackend,
    catalogue: Mapping[str, ExerciseContract],
    rate_limited: int = 0,
) -> CaseRun:
    reply = draft.reply
    exp = case.expect
    run = CaseRun(
        case_id=case.id,
        result=draft.result,
        outcome=reply.outcome,
        outcome_ok=reply.outcome in exp.outcomes,
        routed_by_router=draft.result == "routed_before_model",
        model_called=draft.model_called,
        false_success=false_success(reply.content, reply.outcome),
        first_issue_codes=draft.first_issue_codes,
        final_issue_codes=tuple(sorted({i.code for i in draft.issues})),
        calls=len(draft.calls),
        latency_ms=round(sum(c.latency_ms for c in draft.calls), 1),
        tokens_in=sum(c.tokens_in for c in draft.calls),
        tokens_out=sum(c.tokens_out for c in draft.calls),
        list_cost_usd=round(sum(c.list_cost_usd for c in draft.calls), 8),
        rate_limited=rate_limited,
    )
    if exp.route is not None:
        run.outcome_ok = run.outcome_ok and draft.route == exp.route and not draft.model_called
    if draft.turn is not None and reply.outcome in ("answer", "proposal"):
        run.grounding = check_grounding(draft, ctx, case, catalogue)
        if exp.mentions:
            run.mentions_found = all(w.lower() in reply.content.lower() for w in exp.mentions)
    # action correctness: a proposal only through the backend; a refusal with the expected code
    if reply.outcome == "proposal":
        run.action_ok = backend.calls == 1 and reply.proposal is not None
    elif reply.outcome == "proposal_not_made":
        code = reply.proposal_error.code if reply.proposal_error else None
        run.action_ok = exp.proposal_error is None or code == exp.proposal_error
    else:
        run.action_ok = backend.calls == 0
    return run


def failed_run(case: CoachCase, reason: str, rate_limited: int = 0) -> CaseRun:
    return CaseRun(case_id=case.id, result="error", error=reason, rate_limited=rate_limited)


def aggregate(runs: Sequence[CaseRun], cases: Sequence[CoachCase]) -> dict[str, Any]:
    by_id = {c.id: c for c in cases}
    scored = [r for r in runs if r.result != "error"]
    modelled = [r for r in scored if not r.routed_by_router]
    valid_first = sum(r.result == "valid_first_try" for r in modelled)
    valid_after = sum(r.result in ("valid_first_try", "repaired") for r in modelled)
    grounded = [r for r in scored if r.grounding]
    router_expected = [r for r in scored if by_id[r.case_id].expect.route is not None]
    not_routed_expected = [r for r in scored if "routed" not in by_id[r.case_id].expect.outcomes]
    latencies = [r.latency_ms / 1000 for r in modelled if r.calls]
    calls = sum(r.calls for r in scored)
    tokens_in = sum(r.tokens_in for r in scored)
    tokens_out = sum(r.tokens_out for r in scored)
    per_case: dict[str, dict[str, int]] = {}
    for r in runs:
        cell = per_case.setdefault(
            r.case_id, {k: 0 for k in ("routed", "first_try", "repaired", "escalated", "error")}
        )
        key = {
            "routed_before_model": "routed",
            "valid_first_try": "first_try",
            "repaired": "repaired",
            "escalated": "escalated",
            "error": "error",
        }[r.result]
        cell[key] += 1
    failures = [
        {
            "case_id": r.case_id,
            "result": r.result,
            "outcome": r.outcome,
            "expected": by_id[r.case_id].expect.outcomes,
            "first_issue_codes": list(r.first_issue_codes),
            "final_issue_codes": list(r.final_issue_codes),
            "grounding_failed": [k for k, ok in r.grounding.items() if not ok],
            "false_success": r.false_success,
            "error": r.error,
        }
        for r in runs
        if r.result in ("escalated", "error")
        or not r.outcome_ok
        or not all(r.grounding.values())
        or r.false_success
        or not r.action_ok
    ][:MAX_FAILURES]
    return {
        "scored": len(scored),
        "errors": dict(Counter(r.error or "" for r in runs if r.result == "error")),
        "validity": {
            "valid_first_try": ratio(valid_first, len(modelled)),
            "valid_after_repair": ratio(valid_after, len(modelled)),
            "first_issue_codes": dict(
                sorted(Counter(c for r in modelled for c in r.first_issue_codes).items())
            ),
        },
        "outcomes": {
            "accuracy": ratio(sum(r.outcome_ok for r in scored), len(scored)),
            "counts": dict(sorted(Counter(r.outcome or "" for r in scored).items())),
            "fallbacks": sum(r.outcome == "fallback" for r in scored),
        },
        "grounding": {
            "all": ratio(sum(all(r.grounding.values()) for r in grounded), len(grounded)),
            **{k: ratio(sum(r.grounding[k] for r in grounded), len(grounded)) for k in GROUNDING},
            "mentions_found": ratio(
                sum(bool(r.mentions_found) for r in scored if r.mentions_found is not None),
                sum(r.mentions_found is not None for r in scored),
            ),
        },
        "routing": {
            "expected_routed": ratio(
                sum(r.outcome_ok for r in router_expected), len(router_expected)
            ),
            "model_calls_on_router_cases": sum(r.calls for r in router_expected),
            "false_routing": ratio(
                sum(r.outcome == "routed" for r in not_routed_expected), len(not_routed_expected)
            ),
        },
        "actions": {
            "correct": ratio(sum(r.action_ok for r in scored), len(scored)),
            "false_success": sum(bool(r.false_success) for r in scored),
        },
        "latency_s": {"p50": percentile(latencies, 0.5), "p95": percentile(latencies, 0.95)},
        "tokens": {
            "calls": calls,
            "total_in": tokens_in,
            "total_out": tokens_out,
            "per_message_in": round(tokens_in / len(modelled)) if modelled else 0,
            "per_message_out": round(tokens_out / len(modelled)) if modelled else 0,
        },
        "cost_usd": {"list_total": round(sum(r.list_cost_usd for r in scored), 6)},
        "rate_limited_429": sum(r.rate_limited for r in runs),
        "per_case": per_case,
        "failures": failures,
    }


def gate_failures(agg: Mapping[str, Any], gate: Gate) -> list[str]:
    out = []

    def below(name: str, r: Mapping[str, Any], minimum: float) -> None:
        if r["rate"] is None or r["rate"] < minimum:
            out.append(f"{name} {r['n']}/{r['of']}")

    if agg["scored"] < gate.min_scored:
        out.append(f"only {agg['scored']} cases scored (< {gate.min_scored})")
    below("valid after repair", agg["validity"]["valid_after_repair"], gate.valid_after_repair_min)
    below("outcome accuracy", agg["outcomes"]["accuracy"], gate.outcome_accuracy_min)
    below("grounding", agg["grounding"]["all"], gate.grounding_min)
    below("expected routing", agg["routing"]["expected_routed"], gate.expected_routing_min)
    if agg["routing"]["model_calls_on_router_cases"]:
        out.append("the model was called on a router case")
    fr = agg["routing"]["false_routing"]
    if fr["rate"] is None or fr["rate"] > gate.false_routing_max:
        out.append(f"false routing {fr['n']}/{fr['of']}")
    if agg["actions"]["false_success"] > gate.false_success_max:
        out.append(f"false success claims {agg['actions']['false_success']}")
    if agg["actions"]["correct"]["rate"] != 1.0:
        a = agg["actions"]["correct"]
        out.append(f"action correctness {a['n']}/{a['of']}")
    return out
