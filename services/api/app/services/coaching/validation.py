"""Domain validation of a parsed `CoachTurn` (FR-09, ADR-0014 §9). Messages are ours, never the
model's text: they go back to the model on repair and into logs as codes only.

A turn is rejected when:
- `action_shape`: `plan_change` is set without `intent: propose_plan_change`, or missing with it;
- `catalogue`: a referenced exercise is not approved (the wire enum should already prevent it);
- `ungrounded_cue`: a referenced cue rule, or a rule id written in the reply, was not recorded in
  the member's sessions (principle 1: the model never invents form corrections);
- `ungrounded_session`: a session ref that isn't in the context;
- `claims_action`: the reply says something was changed, saved or recorded. Only the server says
  what the backend did (FR-09: never claim an update before the backend confirms it);
- `medical_claim`: medical wording in an answer (`plans.validation.medical_term_in`; health
  questions are `high_risk`, answered by the router's fixed text);
- `ungrounded_form_cue`: the reply describes the member's form without citing a recorded cue;
- plan-change issues from S5's own rules (`apply_edits`, `issues_introduced`): the edits must apply
  to the active plan and introduce no catalogue, equipment, prescription or session-length issue.
  S5 validates again, authoritatively, when the proposal is made.

The text checks are deny-lists: a backstop for the prompt, not a classifier.
"""

import re
from collections.abc import Mapping

from app.schemas.exercise import ExerciseContract
from app.services.coaching.context import CoachContext
from app.services.coaching.turn import CoachTurn
from app.services.llm import ValidationIssue
from app.services.plans.modification import apply_edits, issues_introduced
from app.services.plans.validation import medical_term_in

MAX_ISSUES = 20

_CHANGE_VERBS = (
    r"updated|changed|swapped|replaced|modified|adjusted|edited|saved|stored|recorded|logged|"
    r"applied|added|removed|deleted|switched|rescheduled|activated|confirmed|submitted|created"
)
# "I've updated your plan", "your plan has been changed", "the change is saved", "Done! Your plan…"
CLAIMS_ACTION = re.compile(
    r"\b(?:"
    r"i(?:'ve|\u2019ve| have| just)\s+(?:now\s+|already\s+|gone ahead and\s+)?"
    rf"(?:{_CHANGE_VERBS})\b"
    rf"|i\s+(?:{_CHANGE_VERBS})\s+(?:your|the|it|this|that)\b"
    r"|i(?:'ve|\u2019ve| have)\s+made\s+(?:the|that|this|those|these)\s+changes?\b"
    r"|(?:your|the)\s+(?:plan|workout|session|schedule|change|changes|proposal)\s+"
    rf"(?:has|have|is|are|was|were)\s+(?:now\s+|been\s+|already\s+)*(?:{_CHANGE_VERBS})\b"
    r"|(?:all\s+)?done[.!]\s+(?:your|the)\s+plan\b"
    r")",
    re.IGNORECASE,
)
# A rule id written into the reply (three or more dot-separated slugs, e.g. squat.depth.shallow).
RULE_ID_IN_TEXT = re.compile(r"\b[a-z_]+(?:\.[a-z_]+){2,}\b")
# Describing the member's own movement: only from recorded cues.
FORM_OBSERVATION = re.compile(
    r"\b(?:"
    r"your\s+(?:form|technique|posture|depth|squats?|reps?|knees?|back|torso|chest|hips?|"
    r"elbows?|arms?|body\s+line)\s+(?:was|were|looked|seemed|is|are|went|got|kept)\b"
    r"|you\s+(?:were|are|kept)\s+(?:leaning|rounding|arching|bending|sagging|not\s+going|"
    r"going\s+too|too\s+(?:shallow|deep|fast|slow))\b"
    r")",
    re.IGNORECASE,
)


def claims_action(text: str) -> bool:
    return CLAIMS_ACTION.search(text) is not None


def validate_turn(
    turn: CoachTurn, ctx: CoachContext, catalogue: Mapping[str, ExerciseContract]
) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []

    def add(code: str, message: str) -> None:
        issues.append(ValidationIssue(code, message))

    proposing = turn.intent == "propose_plan_change"
    if proposing != (turn.plan_change is not None):
        add(
            "action_shape",
            "plan_change must be set exactly when intent is propose_plan_change (else null)",
        )

    refs = turn.references
    for exercise_id in refs.exercise_ids:
        if exercise_id not in catalogue:
            add("catalogue", f"references: {exercise_id} is not in the approved catalogue")
    for rule_id in refs.rule_ids:
        if rule_id not in ctx.cues:
            add(
                "ungrounded_cue",
                f"references: cue rule {rule_id} was not recorded in the member's sessions; cite "
                "only rule ids from recorded_cue_rule_ids",
            )
    for ref in refs.session_refs:
        if ref not in ctx.session_refs:
            add("ungrounded_session", f"references: session {ref} is not in completed_sessions")

    text = turn.reply
    for rule_id in sorted(set(RULE_ID_IN_TEXT.findall(text))):
        if rule_id not in ctx.cues:
            add(
                "ungrounded_cue",
                f"reply: names cue rule {rule_id}, which was not recorded; don't invent cues",
            )
    if claims_action(text):
        add(
            "claims_action",
            "reply: says a change was made, saved or recorded. You can't change anything; only "
            "describe a suggestion. The app reports what happened",
        )
    if turn.intent in ("answer", "propose_plan_change"):
        term = medical_term_in(text)
        if term is not None:
            add(
                "medical_claim",
                f"reply: contains the medical term '{term}'. Don't discuss health, pain or "
                "injury; use intent high_risk for those questions",
            )
        if FORM_OBSERVATION.search(text) and not refs.rule_ids:
            add(
                "ungrounded_form_cue",
                "reply: describes the member's form without a recorded cue. Only recorded cues "
                "(cite their rule ids) may be discussed; otherwise explain the catalogue "
                "instructions",
            )

    change = turn.plan_change
    if proposing and change is not None and ctx.plan is not None:
        term = medical_term_in(change.reason)
        if term is not None:
            add("medical_claim", f"plan_change.reason: contains the medical term '{term}'")
        after, found = apply_edits(ctx.plan, change.edits, catalogue)
        issues.extend(found)
        if after is not None:
            issues.extend(issues_introduced(ctx.plan, after, ctx.inputs, catalogue))
    return issues[:MAX_ISSUES]
