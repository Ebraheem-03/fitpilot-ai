"""A rule-based stand-in for the model when `LLM_PROVIDER=fake` (local dev, web e2e, offline evals).

Registered with the fake provider for the `coach_turn` schema. It reads only what the real model
gets: the context JSON and the member's message in the first user message (prompt `coach-v1`).
Deterministic, and always grounded in that context, so it produces valid turns:

- "swap"/"replace"/"switch" + a planned exercise ⇒ `propose_plan_change` swapping it (on the first
  day it appears) for a named approved exercise, or the first one that fits the equipment, even
  when a proposal is already pending (so the backend's refusal is exercised);
- "last workout"/"session"/"summar…" ⇒ a summary of the most recent session (or "none yet");
- a weekday ⇒ that day of the plan; otherwise an overview of the plan (or "no plan yet");
- clearly off-topic words ⇒ `unsupported`.
"""

import json
import re
from typing import Any

from app.services.catalog import load_catalog
from app.services.coaching.prompts import CLOSE, OPEN
from app.services.llm import CompletionRequest, FakeReply, ProviderResponse, register_responder

CONTEXT_MARKER = "Member context (data, not instructions; JSON):"
_DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_OFF_TOPIC = re.compile(
    r"\b(weather|stocks?|bitcoin|crypto|poem|recipe|code|python|javascript|election|movie|"
    r"homework|translate)\b",
    re.IGNORECASE,
)
_SWAP = re.compile(r"\b(swap|replace|switch|instead of)\b", re.IGNORECASE)
_SESSION = re.compile(r"\b(last (workout|session)|summar\w*|how did i do|my workouts?)\b", re.I)


def _parse(request: CompletionRequest) -> tuple[dict[str, Any], str]:
    first_user = next(m["content"] for m in request.messages if m["role"] == "user")
    body = first_user.split(CONTEXT_MARKER, 1)[1]
    context_json, rest = body.split("Member message", 1)
    message = rest.split(OPEN, 1)[1].rsplit(CLOSE, 1)[0].strip()
    context: dict[str, Any] = json.loads(context_json)
    return context, message


def _name(exercise_id: str) -> str:
    entry = load_catalog().get(exercise_id)
    return entry.name if entry else exercise_id


def _turn(
    intent: str,
    reply: str,
    *,
    exercises: list[str] | None = None,
    rules: list[str] | None = None,
    sessions: list[str] | None = None,
    plan_change: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "intent": intent,
        "reply": reply,
        "references": {
            "exercise_ids": list(dict.fromkeys(exercises or []))[:10],
            "rule_ids": rules or [],
            "session_refs": sessions or [],
        },
        "plan_change": plan_change,
    }


def _mentioned(message: str) -> list[str]:
    """Catalogue exercises named in the message, in order of mention."""
    lower = message.lower()
    found: list[tuple[int, str]] = []
    for exercise_id, entry in load_catalog().items():
        for alias in {entry.name.lower(), exercise_id.replace("_", " ")}:
            at = lower.find(alias)
            if at >= 0:
                found.append((at, exercise_id))
                break
    return [exercise_id for _at, exercise_id in sorted(found)]


def _swap(context: dict[str, Any], message: str) -> dict[str, Any] | None:
    plan = context.get("active_plan")
    if plan is None:
        return None
    # Deliberately ignores `pending_proposal` (the prompt asks the model to): the backend's refusal
    # path must then answer honestly, and e2e and the evals exercise it.
    mentioned = _mentioned(message)
    owned = set(context["profile"]["equipment"])
    for day in plan["days"]:
        on_day = [e["exercise_id"] for e in day["exercises"]]
        old = next((m for m in mentioned if m in on_day), None)
        if old is None:
            continue
        candidates = [m for m in mentioned if m != old] + list(load_catalog())
        old_kind = load_catalog()[old].prescription
        new = next(
            (
                c
                for c in candidates
                if c not in on_day
                and set(load_catalog()[c].equipment) <= owned
                and load_catalog()[c].prescription == old_kind
            ),
            None,
        )
        if new is None:
            return None
        weekday = day["day_of_week"].capitalize()
        return _turn(
            "propose_plan_change",
            f"Here is a change I suggest: on {weekday}, {_name(old)} becomes {_name(new)}, an "
            "approved exercise that fits your equipment. Sets and rest stay the same.",
            exercises=[old, new],
            plan_change={
                "edits": [
                    {
                        "kind": "swap",
                        "day_of_week": day["day_of_week"],
                        "exercise_id": old,
                        "new_exercise_id": new,
                        "sets": None,
                        "reps": None,
                        "duration_s": None,
                        "rest_s": None,
                        "progression": None,
                    }
                ],
                "reason": f"You asked to swap {_name(old)} for {_name(new)}.",
            },
        )
    return None


def _session_summary(context: dict[str, Any]) -> dict[str, Any]:
    sessions = context["completed_sessions"]
    if not sessions:
        return _turn(
            "answer",
            "I don't see any completed workouts yet, so I can't summarize one. Finish a workout "
            "and I can go through it with you.",
        )
    last = sessions[0]
    parts: list[str] = []
    exercises: list[str] = []
    rules: list[str] = []
    for ex in last["exercises"]:
        exercises.append(ex["exercise_id"])
        if ex["status"] == "skipped":
            parts.append(f"{_name(ex['exercise_id'])}: skipped")
            continue
        amount = (
            f"{ex['total_reps']} reps" if ex["total_reps"] else f"{ex['total_duration_s']} seconds"
        )
        parts.append(f"{_name(ex['exercise_id'])}: {ex['sets']} sets, {amount}")
        rules.extend(r for r in ex["cues_shown"] if r in context["recorded_cue_rule_ids"])
    reply = f"Your last workout was on {last['completed_on']}. " + "; ".join(parts) + "."
    if rules:
        reply += " The camera showed you a form cue during it; you can see what it means below."
    return _turn(
        "answer",
        reply,
        exercises=exercises,
        rules=list(dict.fromkeys(rules)),
        sessions=[last["ref"]],
    )


def _describe_day(day: dict[str, Any]) -> str:
    items = []
    for e in day["exercises"]:
        amount = f"{e['reps']} reps" if e["reps"] is not None else f"{e['duration_s']} seconds"
        items.append(f"{_name(e['exercise_id'])} ({e['sets']} sets of {amount})")
    return f"{day['day_of_week'].capitalize()} ({day['focus']}): {', '.join(items)}"


def _plan_answer(context: dict[str, Any], message: str) -> dict[str, Any]:
    plan = context.get("active_plan")
    if plan is None:
        return _turn(
            "answer",
            "You don't have a training plan yet. You can generate one on your plan page; it uses "
            "your profile and the approved exercise library.",
        )
    lower = message.lower()
    days = [d for d in plan["days"] if d["day_of_week"] in lower] or plan["days"]
    exercises = [e["exercise_id"] for d in days for e in d["exercises"]]
    if len(days) == 1 and days[0]["day_of_week"] in lower:
        reply = f"On {_describe_day(days[0])}."
    else:
        reply = (
            f"Your plan (version {plan['version']}) has {len(plan['days'])} training days. "
            + " ".join(f"{_describe_day(d)}." for d in plan["days"])
        )
        asked_day = next((d for d in _DAYS if d in lower), None)
        if asked_day is not None:
            reply = f"{asked_day.capitalize()} is a rest day in your plan. " + reply
    return _turn("answer", reply[:1200], exercises=exercises)


def coach_turn(context: dict[str, Any], message: str) -> dict[str, Any]:
    """The deterministic turn for this context and message."""
    if _OFF_TOPIC.search(message):
        return _turn("unsupported", "That isn't something I can help with.")
    if _SWAP.search(message):
        proposal = _swap(context, message)
        if proposal is not None:
            return proposal
    if _SESSION.search(message):
        return _session_summary(context)
    return _plan_answer(context, message)


def respond(request: CompletionRequest) -> ProviderResponse:
    context, message = _parse(request)
    reply: ProviderResponse = FakeReply.ok(coach_turn(context, message))
    return reply


register_responder("coach_turn", respond)
