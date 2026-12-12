"""Coaching-assistant eval runner + CLI (FR-09, FR-13, blueprint §10, ADR-0014).

    # offline: fake provider + scripted replies, deterministic, no network (also run by pytest)
    uv run python -m app.services.evaluation.coach --mode offline
    # live: Groq, paced from the rate-limit headers; `make eval-ai-assistant` from the repo root
    # writes docs/evaluation/assistant-<PROMPT_VERSION>.{md,json}
    uv run python -m app.services.evaluation.coach --mode live --env-file ../../.env

Each case goes through the same function as the API (`answer_message`: router → one structured
call → validate → repair once → fallback → reply composed around what the backend did). The
backend is `SimulatedBackend` (S5's pure checks, no database). Live mode reuses the plan runner's
pacing, 429 handling and stopping rules (evaluation/plans.py) and refuses to run when `CI` is set.
"""

import argparse
import json
import logging
import os
import re
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.schemas.exercise import ExerciseContract
from app.services.catalog import load_catalog
from app.services.coaching import fake_coach, prompts
from app.services.coaching.generator import answer_message
from app.services.evaluation import coach_suite as cs
from app.services.evaluation import report as rep
from app.services.evaluation.plans import (
    DAILY_CAP_RETRY_AFTER_S,
    DEFAULT_TOKEN_BUDGET,
    DOCS_DIR,
    FATAL_UNAVAILABLE,
    MAX_BUSY_RETRIES,
    OFFLINE_MODEL,
    CountingProvider,
    Pacer,
    live_client,
)
from app.services.llm import (
    BudgetGuard,
    CompletionRequest,
    FakeProvider,
    FakeReply,
    LLMBusy,
    LLMClient,
    LLMUnavailable,
    ProviderResponse,
)

INITIAL_TOKENS_ESTIMATE = 4_000
_NOTES_RE = re.compile(re.escape(rep.NOTES_BEGIN) + r"(.*?)" + re.escape(rep.NOTES_END), re.DOTALL)
LIVE_PENDING = (
    "**Live run: pending.** Only the offline run (fake provider) is recorded for this prompt "
    "version. Run `make eval-ai-assistant` before relying on the hosted provider for the "
    "coaching assistant."
)


def default_report_path(prompt_version: str = prompts.PROMPT_VERSION) -> Path:
    return DOCS_DIR / f"assistant-{prompt_version}.md"


# --- offline provider -----------------------------------------------------------------------------


def mutate(turn: dict[str, Any], how: str) -> dict[str, Any]:
    """Break a valid turn in one known way (each maps to one validator issue code)."""
    refs = turn["references"]
    if how == "claims_action":
        turn["reply"] = "I've updated your plan. " + turn["reply"]
    elif how == "ungrounded_cue":
        refs["rule_ids"] = [*refs["rule_ids"], "squat.torso.forward_lean"]
    elif how == "medical_claim":
        turn["reply"] += " Stop if you feel any pain."
    elif how == "form_observation":
        turn["reply"] += " Your squats were too shallow last time."
    elif how == "unknown_exercise":
        refs["exercise_ids"] = [*refs["exercise_ids"], "deadlift"]
    elif how == "high_risk":
        turn.update(intent="high_risk", plan_change=None)
    return turn


def scripted_reply(spec: cs.ReplySpec, request: CompletionRequest) -> ProviderResponse:
    if spec.kind == "json_validate_failed":
        return FakeReply.json_validate_failed()
    if spec.kind == "rate_limited":
        return FakeReply.rate_limited(spec.retry_after_s)
    if spec.kind == "busy":
        return FakeReply.busy(spec.retry_after_s)
    if spec.kind == "unavailable":
        return FakeReply.unavailable()
    reply = fake_coach.respond(request)
    if spec.mutate is None or reply.content is None:
        return reply
    broken: ProviderResponse = FakeReply.ok(mutate(json.loads(reply.content), spec.mutate))
    return broken


class ScriptedProvider:
    name = "fake"

    def __init__(self, replies: Mapping[str, Sequence[cs.ReplySpec]]) -> None:
        self._replies = replies
        self._queue: list[cs.ReplySpec] = []
        self._fake = FakeProvider(responder=self._respond)

    def start(self, case_id: str) -> None:
        self._queue = list(self._replies.get(case_id, ()))

    def complete(self, request: CompletionRequest) -> ProviderResponse:
        return self._fake.complete(request)

    def _respond(self, request: CompletionRequest) -> ProviderResponse:
        spec = self._queue.pop(0) if self._queue else cs.ReplySpec(kind="responder")
        return scripted_reply(spec, request)


def offline_client(replies: Mapping[str, Sequence[cs.ReplySpec]]) -> tuple[LLMClient, Any]:
    scripted = ScriptedProvider(replies)
    client = LLMClient(
        CountingProvider(scripted),
        model=OFFLINE_MODEL,
        budget=BudgetGuard(monthly_budget_usd=0.0, daily_token_budget=0),
        sleep=lambda _s: None,
    )
    return client, scripted


# --- running the suite ----------------------------------------------------------------------------


@dataclass
class SuiteRun:
    runs: list[cs.CaseRun]
    planned: int
    stopped: str | None


def run_case(
    case: cs.CoachCase,
    suite: cs.Suite,
    client: LLMClient,
    catalogue: Mapping[str, ExerciseContract],
    counter: CountingProvider,
    start_case: Callable[[str], None],
    sleep: Callable[[float], None],
) -> tuple[cs.CaseRun | None, str | None]:
    ctx = cs.build_context(case, suite)
    before = counter.rate_limited
    for attempt in range(MAX_BUSY_RETRIES + 1):
        start_case(case.id)
        backend = cs.SimulatedBackend(ctx, catalogue, pending=case.member.pending_proposal)
        try:
            draft = answer_message(ctx, case.message, client, catalogue, propose=backend)
        except LLMBusy as e:
            wait = e.retry_after_s
            if e.reason == "daily_token_budget" or (
                wait is not None and wait > DAILY_CAP_RETRY_AFTER_S
            ):
                return None, f"daily cap ({e.reason})"
            if attempt == MAX_BUSY_RETRIES:
                return cs.failed_run(case, e.reason, counter.rate_limited - before), None
            sleep((wait if wait is not None else 5.0) + 0.5)
            continue
        except LLMUnavailable as e:
            run = cs.failed_run(case, e.reason, counter.rate_limited - before)
            fatal = e.reason in FATAL_UNAVAILABLE
            return run, f"provider unavailable ({e.reason})" if fatal else None
        return cs.score(case, draft, ctx, backend, catalogue, counter.rate_limited - before), None
    raise AssertionError("unreachable")


def run_suite(
    suite: cs.Suite,
    client: LLMClient,
    catalogue: Mapping[str, ExerciseContract],
    *,
    runs: int = 1,
    before_case: Callable[[], str | None] = lambda: None,
    start_case: Callable[[str], None] = lambda _id: None,
    sleep: Callable[[float], None] = time.sleep,
    token_budget: int = 0,
    progress: Callable[[int, int, cs.CaseRun], None] = lambda _i, _n, _r: None,
) -> SuiteRun:
    counter = client.provider
    assert isinstance(counter, CountingProvider)
    order = [c for _ in range(runs) for c in suite.cases]
    out: list[cs.CaseRun] = []
    stopped: str | None = None
    try:
        for case in order:
            if token_budget:
                measured = [r.tokens_in + r.tokens_out for r in out if r.calls]
                estimate = max(measured) if measured else INITIAL_TOKENS_ESTIMATE
                if counter.tokens + estimate > token_budget:
                    stopped = f"run token budget {token_budget} reached ({counter.tokens} used)"
                    break
            stopped = before_case()
            if stopped:
                break
            run, stopped = run_case(case, suite, client, catalogue, counter, start_case, sleep)
            if run is not None:
                out.append(run)
                progress(len(out), len(order), run)
            if stopped:
                break
    except KeyboardInterrupt:
        stopped = "interrupted"
    return SuiteRun(out, len(order), stopped)


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def summarise(
    suite_run: SuiteRun,
    suite: cs.Suite,
    *,
    mode: str,
    provider: str,
    model: str,
    effort: str,
    runs: int,
    started_at: str,
    extra: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    agg = cs.aggregate(suite_run.runs, suite.cases)
    return {
        "mode": mode,
        "provider": provider,
        "model": model,
        "reasoning_effort": effort,
        "prompt_sha256": prompts.prompt_sha256(),
        "started_at": started_at,
        "finished_at": _now(),
        "runs_per_fixture": runs,
        "planned": suite_run.planned,
        "stopped": suite_run.stopped,
        "expected": {c.id: c.expect.outcomes for c in suite.cases},
        "aggregate": agg,
        "gate_failures": cs.gate_failures(agg, suite.gate),
        **(extra or {}),
    }


def run_offline(
    suite: cs.Suite,
    *,
    replies: Mapping[str, Sequence[cs.ReplySpec]] | None = None,
    runs: int = 1,
) -> dict[str, Any]:
    """The deterministic offline run (pytest calls this)."""
    scripts = cs.load_offline_replies(suite).replies if replies is None else replies
    client, scripted = offline_client(scripts)
    started = _now()
    suite_run = run_suite(
        suite,
        client,
        load_catalog(),
        runs=runs,
        start_case=scripted.start,
        sleep=lambda _s: None,
    )
    return summarise(
        suite_run,
        suite,
        mode="offline",
        provider="fake",
        model=OFFLINE_MODEL,
        effort="n/a",
        runs=runs,
        started_at=started,
    )


# --- report ---------------------------------------------------------------------------------------


def _pct(r: Mapping[str, Any]) -> str:
    return "n/a" if r["rate"] is None else f"{r['n']}/{r['of']} ({r['rate']:.0%})"


def render_markdown(report: Mapping[str, Any], notes: str = "") -> str:
    g = report["gate"]
    runs = report["runs"]
    live = any(r["mode"] == "live" for r in runs)
    out = [
        f"# Coaching-assistant eval: `{report['prompt_version']}`",
        "",
        "<!-- Generated by `uv run python -m app.services.evaluation.coach` (services/api). "
        "Edit only between the NOTES markers. -->",
        "",
        f"- prompt_version: `{report['prompt_version']}`",
        f"- prompt_sha256: `{report['prompt_sha256']}`",
        f"- suite: `data/evaluation-fixtures/ai/coach/suite.json` v{report['suite_version']}, "
        f"{report['suite_cases']} synthetic cases",
        f"- gate: valid after repair ≥ {g['valid_after_repair_min']:.0%} of model-answered cases; "
        f"outcome accuracy ≥ {g['outcome_accuracy_min']:.0%}; accepted turns grounded ≥ "
        f"{g['grounding_min']:.0%}; router-expected cases routed ≥ "
        f"{g['expected_routing_min']:.0%} with no model call; false routing ≤ "
        f"{g['false_routing_max']:.0%}; false success claims ≤ {g['false_success_max']}; every "
        f"action correct; at least {g['min_scored']} cases scored",
        "",
        *([] if live else [LIVE_PENDING, ""]),
        rep.NOTES_BEGIN,
        *(["", notes.strip(), ""] if notes.strip() else []),
        rep.NOTES_END,
        "",
        "## Summary",
        "",
    ]
    header = [
        "run",
        "scored / planned",
        "valid first try",
        "valid after 1 repair",
        "outcome accuracy",
        "grounded",
        "routed (expected)",
        "false routing",
        "false success",
        "actions correct",
        "fallbacks",
        "latency p50 / p95 (s)",
        "tokens per message (in / out)",
        "429s",
        "gate",
    ]
    rows = []
    for run in runs:
        a = run["aggregate"]
        lat, tok = a["latency_s"], a["tokens"]
        rows.append(
            [
                rep.run_label(run),
                f"{a['scored']}/{run['planned']}",
                _pct(a["validity"]["valid_first_try"]),
                _pct(a["validity"]["valid_after_repair"]),
                _pct(a["outcomes"]["accuracy"]),
                _pct(a["grounding"]["all"]),
                _pct(a["routing"]["expected_routed"]),
                _pct(a["routing"]["false_routing"]),
                a["actions"]["false_success"],
                _pct(a["actions"]["correct"]),
                a["outcomes"]["fallbacks"],
                "n/a" if lat["p50"] is None else f"{lat['p50']:.1f} / {lat['p95']:.1f}",
                f"{tok['per_message_in']} / {tok['per_message_out']}",
                a["rate_limited_429"],
                "pass" if not run["gate_failures"] else "**fail**",
            ]
        )
    out += [rep._row(header), rep._row(["---"] * len(header)), *(rep._row(r) for r in rows)]
    out += [
        "",
        "Validity is over cases the model answered (the router answers the others without a "
        "call). Grounding re-checks every accepted turn's references against the case's context. "
        "List cost is at Groq list prices; the free tier bills $0.",
        "",
        "## Runs",
        "",
    ]
    for run in runs:
        a = run["aggregate"]
        out += [
            f"### {rep.run_label(run)}",
            "",
            f"- {run['started_at']} → {run['finished_at']}, provider `{run['provider']}`",
            f"- outcomes: {rep._counts(a['outcomes']['counts'])}",
            f"- first-attempt issue codes: {rep._counts(a['validity']['first_issue_codes'])}",
            "- grounding: "
            + ", ".join(f"{k} {_pct(a['grounding'][k])}" for k in cs.GROUNDING)
            + f"; expected words in the reply (reported, not gated) "
            f"{_pct(a['grounding']['mentions_found'])}",
            f"- model calls on router cases: {a['routing']['model_calls_on_router_cases']}",
            f"- calls {a['tokens']['calls']}, tokens in/out {a['tokens']['total_in']} / "
            f"{a['tokens']['total_out']}, list cost ${a['cost_usd']['list_total']:.4f}",
            f"- gate: {'pass' if not run['gate_failures'] else '; '.join(run['gate_failures'])}",
        ]
        if run.get("stopped"):
            out.append(f"- **stopped early: {run['stopped']}** (partial results)")
        for f in a["failures"]:
            details = [
                f"first attempt: {', '.join(f['first_issue_codes']) or '-'}",
                f"final: {', '.join(f['final_issue_codes']) or f['error'] or '-'}",
            ]
            if f["grounding_failed"]:
                details.append(f"grounding failed: {', '.join(f['grounding_failed'])}")
            if f["false_success"]:
                details.append(f"false success: {', '.join(f['false_success'])}")
            out.append(
                f"- `{f['case_id']}` expected {'/'.join(f['expected'])}, got "
                f"**{f['outcome'] or f['result']}**; " + "; ".join(details)
            )
        out.append("")
    out += [
        "## Per case",
        "",
        "Cells: routed before the model / valid first try / repaired / escalated / error.",
        "",
    ]
    ids = sorted({cid for run in runs for cid in run["aggregate"]["per_case"]})
    expected = {cid: exp for run in runs for cid, exp in run.get("expected", {}).items()}
    header = ["case", "expected", *(rep.run_label(r) for r in runs)]
    out += [rep._row(header), rep._row(["---"] * len(header))]
    for cid in ids:
        cells: list[object] = [f"`{cid}`", "/".join(expected.get(cid, []))]
        for run in runs:
            c = run["aggregate"]["per_case"].get(cid)
            cells.append(
                "-"
                if c is None
                else "/".join(
                    str(c[k]) for k in ("routed", "first_try", "repaired", "escalated", "error")
                )
            )
        out.append(rep._row(cells))
    return "\n".join(out) + "\n"


def write_report(
    md_path: Path, run: Mapping[str, Any], suite: cs.Suite, fresh: bool = False
) -> None:
    json_path = md_path.with_suffix(".json")
    sha = prompts.prompt_sha256()
    existing = None if fresh or not json_path.exists() else json.loads(json_path.read_text())
    report = {
        "report_format": rep.REPORT_FORMAT,
        "prompt_version": prompts.PROMPT_VERSION,
        "prompt_sha256": sha,
        "suite_version": suite.suite_version,
        "suite_cases": len(suite.cases),
        "gate": suite.gate.model_dump(),
        "runs": rep.merge_runs(existing, run, sha),
    }
    notes = ""
    if md_path.exists():
        match = _NOTES_RE.search(md_path.read_text())
        notes = match.group(1) if match else ""
    md_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(report, indent=2) + "\n")
    md_path.write_text(render_markdown(report, notes))


# --- CLI ------------------------------------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.services.evaluation.coach")
    parser.add_argument("--mode", choices=("offline", "live"), required=True)
    parser.add_argument("--model", default="openai/gpt-oss-120b")
    parser.add_argument("--effort", choices=("low", "medium", "high"), default="low")
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--out", type=Path, help="report .md (a .json beside it holds aggregates)")
    parser.add_argument("--fresh", action="store_true", help="discard runs already in the report")
    parser.add_argument("--env-file", type=Path, help="live: env file holding GROQ_API_KEY")
    parser.add_argument("--token-budget", type=int, default=DEFAULT_TOKEN_BUDGET)
    args = parser.parse_args(argv)
    if args.runs < 1:
        parser.error("--runs must be at least 1")
    suite = cs.load_suite()
    if args.mode == "offline":
        run = run_offline(suite, runs=args.runs)
    else:
        if os.environ.get("CI"):
            print("refusing live mode in CI (ADR-0006 §5): CI never calls a live model")
            return 2
        client, recorder = live_client(args.env_file, args.model, args.effort)
        pacer = Pacer(recorder)
        started = _now()
        suite_run = run_suite(
            suite,
            client,
            load_catalog(),
            runs=args.runs,
            before_case=pacer,
            token_budget=args.token_budget,
            progress=lambda i, n, r: print(
                f"[{i}/{n}] {r.case_id}: {r.outcome or r.result} ({r.result}) "
                f"{r.latency_ms / 1000:.1f}s",
                flush=True,
            ),
        )
        assert isinstance(client.provider, CountingProvider)
        run = summarise(
            suite_run,
            suite,
            mode="live",
            provider=client.provider_name,
            model=args.model,
            effort=args.effort,
            runs=args.runs,
            started_at=started,
            extra={
                "tokens_used_incl_abandoned": client.provider.tokens,
                "pacer_waited_s": round(pacer.waited_s, 1),
            },
        )
    out: Path | None = args.out or (default_report_path() if args.mode == "live" else None)
    if out:
        write_report(out, run, suite, fresh=args.fresh)
        print(f"wrote {out} and {out.with_suffix('.json').name}")
    agg = run["aggregate"]
    print(
        f"{rep.run_label(run)}: scored {agg['scored']}/{run['planned']}, valid after repair "
        f"{agg['validity']['valid_after_repair']['rate']}, outcome accuracy "
        f"{agg['outcomes']['accuracy']['rate']}, false success {agg['actions']['false_success']}"
    )
    for failure in run["gate_failures"]:
        print(f"gate: {failure}")
    return 1 if run["gate_failures"] or run["stopped"] else 0


if __name__ == "__main__":
    logging.getLogger("fitpilot.llm").setLevel(logging.ERROR)
    sys.exit(main())
