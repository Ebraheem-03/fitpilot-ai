"""What the assistant may know about the member (blueprint §9 "authorized context", ADR-0014 §7).

Assembled by the server for the authenticated member before the model is called; the model
can't ask for anything else. Exactly:

- the five plan-relevant profile fields (`PlanInputs`: goal, experience, days, minutes, equipment);
- the active plan (days, exercises, prescriptions, focus, rationale) and its version, and whether
  a proposal is already waiting for the member;
- the last `MAX_SESSIONS` completed sessions as structured digests: date, per exercise the status,
  skip reason, set count, reps or seconds, whether the camera tracked it, the cues shown (rule ids
  and counts), perceived difficulty. **Never session notes** (free text the member typed) and no
  ids: sessions are `S1` (most recent) … `S5`;
- the catalogue (names, equipment, instructions), which is approved knowledge;
- with chat-storage consent, the last `HISTORY_MESSAGES` messages of the conversation.

Pure: building it from rows is `from_records`; the database reads are in service.py.
"""

import json
import re
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from app.schemas.exercise import ExerciseContract
from app.schemas.plan import TrainingPlan
from app.schemas.session import SessionSummary
from app.services.llm import Message
from app.services.plans.inputs import PlanInputs

MAX_SESSIONS = 5
HISTORY_MESSAGES = 6
# history is quoted back as data; a very long old reply is cut, not dropped
HISTORY_CHARS = 600


@dataclass(frozen=True)
class RecordedCue:
    """A cue rule the member was shown in the sessions in context (built from stored events)."""

    rule_id: str
    message_id: str
    exercise_id: str
    session_id: uuid.UUID
    times_shown: int
    last_measurements: Mapping[str, float]


@dataclass(frozen=True)
class SessionDigest:
    ref: str
    session_id: uuid.UUID
    completed_on: str
    perceived_difficulty: int | None
    exercises: tuple[Mapping[str, Any], ...]


@dataclass(frozen=True)
class CoachContext:
    inputs: PlanInputs
    plan: TrainingPlan | None = None
    plan_version: int | None = None
    pending_proposal_version: int | None = None
    sessions: tuple[SessionDigest, ...] = ()
    cues: Mapping[str, RecordedCue] = field(default_factory=dict)
    history: tuple[Message, ...] = ()

    @property
    def session_refs(self) -> dict[str, uuid.UUID]:
        return {s.ref: s.session_id for s in self.sessions}

    def prompt_data(self) -> dict[str, Any]:
        """The member context as it goes into the prompt (JSON)."""
        plan: dict[str, Any] | None = None
        if self.plan is not None:
            plan = {
                "version": self.plan_version,
                "rationale": self.plan.rationale,
                "days": [
                    {
                        "day_of_week": d.day_of_week,
                        "focus": d.focus,
                        "exercises": [
                            {
                                "exercise_id": e.exercise_id,
                                "sets": e.sets,
                                "reps": e.reps,
                                "duration_s": e.duration_s,
                                "rest_s": e.rest_s,
                                # no `progression`: a swap stores the member's own text there,
                                # and no member-typed free text may reach the prompt except their
                                # message and the quoted history (ADR-0014 §7)
                            }
                            for e in d.exercises
                        ],
                    }
                    for d in self.plan.days
                ],
            }
        return {
            "profile": self.inputs.prompt_fields(),
            "active_plan": plan,
            "pending_proposal": (
                None
                if self.pending_proposal_version is None
                else {"version": self.pending_proposal_version}
            ),
            "completed_sessions": [
                {
                    "ref": s.ref,
                    "completed_on": s.completed_on,
                    "perceived_difficulty": s.perceived_difficulty,
                    "exercises": list(s.exercises),
                }
                for s in self.sessions
            ],
            "recorded_cue_rule_ids": sorted(self.cues),
            "conversation_so_far": [
                {"role": m["role"], "content": m["content"]} for m in self.history
            ],
        }

    def prompt_json(self) -> str:
        return json.dumps(self.prompt_data(), indent=1, ensure_ascii=False)


def _digest_exercise(ex: Any) -> dict[str, Any]:
    cues: dict[str, int] = {}
    for cue in ex.cues:
        cues[cue.rule_id] = cues.get(cue.rule_id, 0) + 1
    return {
        "exercise_id": ex.exercise_id,
        "status": ex.status,
        "skip_reason": ex.skip_reason,
        "sets": len(ex.sets),
        "total_reps": ex.total_reps,
        "total_duration_s": ex.total_duration_s,
        "tracked_by_camera": ex.tracked,
        "cues_shown": cues,
        "perceived_difficulty": ex.perceived_difficulty,
    }


def digest_sessions(
    sessions: Sequence[tuple[uuid.UUID, datetime, Mapping[str, Any]]],
) -> tuple[tuple[SessionDigest, ...], dict[str, RecordedCue]]:
    """(session id, completed at, stored summary JSON), newest first ⇒ digests and recorded cues.
    Notes are dropped here: they never reach the prompt."""
    digests: list[SessionDigest] = []
    counts: dict[str, int] = {}
    latest: dict[str, tuple[datetime, Any, str, uuid.UUID]] = {}
    for i, (session_id, completed_at, raw) in enumerate(sessions[:MAX_SESSIONS]):
        summary = SessionSummary.model_validate(raw)
        digests.append(
            SessionDigest(
                ref=f"S{i + 1}",
                session_id=session_id,
                completed_on=completed_at.date().isoformat(),
                perceived_difficulty=summary.perceived_difficulty,
                exercises=tuple(_digest_exercise(ex) for ex in summary.exercises),
            )
        )
        for ex in summary.exercises:
            for cue in ex.cues:
                counts[cue.rule_id] = counts.get(cue.rule_id, 0) + 1
                seen = latest.get(cue.rule_id)
                if seen is None or cue.shown_at > seen[0]:
                    latest[cue.rule_id] = (cue.shown_at, cue, ex.exercise_id, session_id)
    cues = {
        rule_id: RecordedCue(
            rule_id=rule_id,
            message_id=cue.message_id,
            exercise_id=exercise_id,
            session_id=session_id,
            times_shown=counts[rule_id],
            last_measurements=dict(cue.measurements),
        )
        for rule_id, (_at, cue, exercise_id, session_id) in latest.items()
    }
    return tuple(digests), cues


_MARKERS = re.compile(r"<<<|>>>")


def strip_delimiters(text: str) -> str:
    """Remove the data-block delimiters from member text. Repeated until nothing changes: one
    pass can join the pieces around a removed marker into a new one (`>><<<>` -> `>>>`)."""
    while True:
        stripped = _MARKERS.sub("", text)
        if stripped == text:
            return stripped
        text = stripped


def history_messages(rows: Sequence[tuple[str, str]]) -> tuple[Message, ...]:
    """(role, content) oldest first ⇒ the last HISTORY_MESSAGES as chat roles."""
    out: list[Message] = []
    for role, content in rows[-HISTORY_MESSAGES:]:
        out.append(
            {
                "role": "user" if role == "member" else "assistant",
                # the delimiters of the member-message block can't appear in quoted history
                "content": strip_delimiters(content[:HISTORY_CHARS]),
            }
        )
    return tuple(out)


def catalogue_rows(catalogue: Mapping[str, ExerciseContract]) -> str:
    """The approved exercises as prompt table rows: the assistant's knowledge source."""
    rows = []
    for e in catalogue.values():
        how = " ".join([*e.instructions, *e.technique_considerations]).replace("|", "/")
        rows.append(
            f"| {e.id} | {e.name} | {', '.join(e.equipment) or 'none'} | {e.prescription} | "
            f"{', '.join(e.target_muscles)} | {how} |"
        )
    return "\n".join(rows)
