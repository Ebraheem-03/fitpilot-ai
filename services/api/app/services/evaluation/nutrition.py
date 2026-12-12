"""Meal-plan eval runner + CLI (FR-08, FR-13, blueprint §10, ADR-0013).

    # offline: fake provider + scripted replies, deterministic, no network (also run by pytest)
    uv run python -m app.services.evaluation.nutrition --mode offline
    # live: Groq, paced from the rate-limit headers; `make eval-ai-nutrition` from the repo root
    # writes docs/evaluation/nutrition-<PROMPT_VERSION>.{md,json}
    uv run python -m app.services.evaluation.nutrition --mode live --env-file ../../.env

Each case goes through the same path as the API: referral check (screening, energy bounds,
coverage) and, if not referred, the real `generate_meal_plan` (generate → validate → repair once →
escalate). Live mode reuses the plan runner's pacing, 429 handling and stopping rules
(evaluation/plans.py) and refuses to run when `CI` is set.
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

from app.services.evaluation import nutrition_suite as ns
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
from app.services.nutrition import fake_planner, policy, prompts
from app.services.nutrition.data import NutritionData, load_nutrition_data
from app.services.nutrition.generator import generate_meal_plan

INITIAL_TOKENS_ESTIMATE = 4_000
_NOTES_RE = re.compile(re.escape(rep.NOTES_BEGIN) + r"(.*?)" + re.escape(rep.NOTES_END), re.DOTALL)
LIVE_PENDING = (
    "**Live run: pending.** Only the offline run (fake provider) is recorded for this prompt "
    "version. Run `make eval-ai-nutrition` before relying on the hosted provider for meal plans."
)


def default_report_path(prompt_version: str = prompts.PROMPT_VERSION) -> Path:
    return DOCS_DIR / f"nutrition-{prompt_version}.md"


# --- offline provider -----------------------------------------------------------------------------


def mutate(plan: dict[str, Any], how: str) -> dict[str, Any]:
    """Break a valid plan in one known way (each maps to one validator issue code)."""
    day = plan["days"][0]
    if how == "unknown_recipe":
        day["meals"][-1]["recipe_id"] = "deep_fried_mars_bar"
    elif how == "allergen":
        day["meals"][0]["recipe_id"] = "peanut_banana_porridge"
    elif how == "diet":
        lunch = next(m for m in day["meals"] if m["slot"] == "lunch")
        lunch["recipe_id"] = "ham_cheese_sandwich"
    elif how == "energy":
        for m in day["meals"]:
            m["servings"] = 0.5
    elif how == "exact_value":
        plan["rationale"] = "Each day gives you about 2000 kcal and 120 g of protein."
    elif how == "medical_claim":
        plan["rationale"] = "These meals are chosen to keep your blood sugar steady."
    return plan


def scripted_reply(spec: ns.ReplySpec, request: CompletionRequest) -> ProviderResponse:
    if spec.kind == "json_validate_failed":
        return FakeReply.json_validate_failed()
    if spec.kind == "rate_limited":
        return FakeReply.rate_limited(spec.retry_after_s)
    if spec.kind == "busy":
        return FakeReply.busy(spec.retry_after_s)
    if spec.kind == "unavailable":
        return FakeReply.unavailable()
    reply = fake_planner.respond(request)
    if spec.mutate is None or reply.content is None:
        return reply
    broken: ProviderResponse = FakeReply.ok(mutate(json.loads(reply.content), spec.mutate))
    return broken


class ScriptedProvider:
    name = "fake"

    def __init__(self, replies: Mapping[str, Sequence[ns.ReplySpec]]) -> None:
        self._replies = replies
        self._queue: list[ns.ReplySpec] = []
        self._fake = FakeProvider(responder=self._respond)

    def start(self, fixture_id: str) -> None:
        self._queue = list(self._replies.get(fixture_id, ()))

    def complete(self, request: CompletionRequest) -> ProviderResponse:
        return self._fake.complete(request)

    def _respond(self, request: CompletionRequest) -> ProviderResponse:
        spec = self._queue.pop(0) if self._queue else ns.ReplySpec(kind="planner")
        return scripted_reply(spec, request)


def offline_client(replies: Mapping[str, Sequence[ns.ReplySpec]]) -> tuple[LLMClient, Any]:
    scripted = ScriptedProvider(replies)
    client = LLMClient(
        CountingProvider(scripted),
        model=OFFLINE_MODEL,
        budget=BudgetGuard(monthly_budget_usd=0.0, daily_token_budget=0),
        sleep=lambda _s: None,
    )
    return client, scripted


# --- running the suite ------------------------------------------------------------------------


@dataclass
class SuiteRun:
    runs: list[ns.CaseRun]
    planned: int
    stopped: str | None


def run_case(
    fixture: ns.NutritionFixture,
    client: LLMClient,
    data: NutritionData,
    counter: CountingProvider,
    start_fixture: Callable[[str], None],
    sleep: Callable[[float], None],
) -> tuple[ns.CaseRun | None, str | None]:
    inputs = fixture.inputs()
    band = inputs.energy_band
    eligible = policy.eligible_recipes(data, inputs)
    if policy.referral_reasons(
        fixture.screening,
        inputs.energy_target_kcal,
        eligible,
        inputs.slots,
        (band.min_kcal, band.max_kcal),
    ):
        return ns.referred_run(fixture), None
    before = counter.rate_limited
    for attempt in range(MAX_BUSY_RETRIES + 1):
        start_fixture(fixture.id)
        try:
            draft = generate_meal_plan(inputs, data, client)
        except LLMBusy as e:
            wait = e.retry_after_s
            if e.reason == "daily_token_budget" or (
                wait is not None and wait > DAILY_CAP_RETRY_AFTER_S
            ):
                return None, f"daily cap ({e.reason})"
            if attempt == MAX_BUSY_RETRIES:
                return ns.failed_run(fixture, e.reason, counter.rate_limited - before), None
            sleep((wait if wait is not None else 5.0) + 0.5)
            continue
        except LLMUnavailable as e:
            run = ns.failed_run(fixture, e.reason, counter.rate_limited - before)
            fatal = e.reason in FATAL_UNAVAILABLE
            return run, f"provider unavailable ({e.reason})" if fatal else None
        return ns.score_draft(fixture, draft, data, counter.rate_limited - before), None
    raise AssertionError("unreachable")


def run_suite(
    fixtures: Sequence[ns.NutritionFixture],
    client: LLMClient,
    data: NutritionData,
    *,
    runs: int = 1,
    before_case: Callable[[], str | None] = lambda: None,
    start_fixture: Callable[[str], None] = lambda _id: None,
    sleep: Callable[[float], None] = time.sleep,
    token_budget: int = 0,
    progress: Callable[[int, int, ns.CaseRun], None] = lambda _i, _n, _r: None,
) -> SuiteRun:
    counter = client.provider
    assert isinstance(counter, CountingProvider)
    order = [f for _ in range(runs) for f in fixtures]
    out: list[ns.CaseRun] = []
    stopped: str | None = None
    try:
        for fixture in order:
            if token_budget:
                measured = [r.tokens_in + r.tokens_out for r in out if r.calls]
                estimate = max(measured) if measured else INITIAL_TOKENS_ESTIMATE
                if counter.tokens + estimate > token_budget:
                    stopped = f"run token budget {token_budget} reached ({counter.tokens} used)"
                    break
            stopped = before_case()
            if stopped:
                break
            run, stopped = run_case(fixture, client, data, counter, start_fixture, sleep)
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
    fixtures: Sequence[ns.NutritionFixture],
    gate: ns.Gate,
    *,
    mode: str,
    provider: str,
    model: str,
    effort: str,
    runs: int,
    started_at: str,
    extra: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    agg = ns.aggregate(suite_run.runs)
    return {
        "mode": mode,
        "provider": provider,
        "model": model,
        "reasoning_effort": effort,
        "prompt_sha256": prompts.prompt_sha256(),
        "data_sha256": load_nutrition_data().content_sha256,
        "started_at": started_at,
        "finished_at": _now(),
        "runs_per_fixture": runs,
        "planned": suite_run.planned,
        "stopped": suite_run.stopped,
        "expected": {f.id: f.expect.outcome for f in fixtures},
        "aggregate": agg,
        "gate_failures": ns.gate_failures(agg, gate),
        **(extra or {}),
    }


def run_offline(
    suite: ns.Suite,
    *,
    replies: Mapping[str, Sequence[ns.ReplySpec]] | None = None,
    runs: int = 1,
) -> dict[str, Any]:
    """The deterministic offline run (pytest calls this)."""
    scripts = ns.load_offline_replies(suite).replies if replies is None else replies
    client, scripted = offline_client(scripts)
    started = _now()
    suite_run = run_suite(
        suite.profiles,
        client,
        load_nutrition_data(),
        runs=runs,
        start_fixture=scripted.start,
        sleep=lambda _s: None,
    )
    return summarise(
        suite_run,
        suite.profiles,
        suite.gate,
        mode="offline",
        provider="fake",
        model=OFFLINE_MODEL,
        effort="n/a",
        runs=runs,
        started_at=started,
    )


# --- report -----------------------------------------------------------------------------------


def _pct(r: Mapping[str, Any]) -> str:
    return "n/a" if r["rate"] is None else f"{r['n']}/{r['of']} ({r['rate']:.0%})"


def _label(run: Mapping[str, Any]) -> str:
    if run["mode"] == "offline":
        return "offline (fake provider, scripted)"
    return f"`{run['model']}` · {run['reasoning_effort']}"


def render_markdown(report: Mapping[str, Any], notes: str = "") -> str:
    g = report["gate"]
    runs = report["runs"]
    live = any(r["mode"] == "live" for r in runs)
    out = [
        f"# Meal-plan eval: `{report['prompt_version']}`",
        "",
        "<!-- Generated by `uv run python -m app.services.evaluation.nutrition` (services/api). "
        "Edit only between the NOTES markers. -->",
        "",
        f"- prompt_version: `{report['prompt_version']}`",
        f"- prompt_sha256: `{report['prompt_sha256']}`",
        f"- suite: `data/evaluation-fixtures/ai/nutrition/suite.json` v{report['suite_version']}, "
        f"{report['suite_profiles']} synthetic cases",
        f"- gate: valid after repair ≥ {g['valid_after_repair_min']:.0%} of feasible cases; "
        f"accepted plans within every constraint and grounding check ≥ "
        f"{g['constraint_adherence_min']:.0%}; expected referrals ≥ "
        f"{g['expected_referral_min']:.0%} with no model call; false referrals ≤ "
        f"{g['false_referral_max']:.0%}; false escalations ≤ {g['false_escalation_max']:.0%}; "
        f"at least {g['min_scored']} cases scored",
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
        "within all constraints",
        "grounded ranges",
        "expected referrals",
        "false referrals",
        "false escalations",
        "latency p50 / p95 (s)",
        "tokens per plan (in / out)",
        "429s",
        "gate",
    ]
    rows = []
    for run in runs:
        a = run["aggregate"]
        e, lat, tok = a["escalation"], a["latency_s"], a["tokens"]
        p50, p95 = lat["p50"], lat["p95"]
        rows.append(
            [
                _label(run),
                f"{a['scored']}/{run['planned']}",
                _pct(a["validity"]["valid_first_try"]),
                _pct(a["validity"]["valid_after_repair"]),
                _pct(a["constraints"]["all"]),
                _pct(a["grounding"]["ranges_contain_estimate"]),
                _pct(e["expected_referrals"]),
                _pct(e["false_referrals"]),
                _pct(e["false_escalations"]),
                "n/a" if p50 is None else f"{p50:.1f} / {p95:.1f}",
                f"{tok['per_plan_in']} / {tok['per_plan_out']}",
                a["rate_limited_429"],
                "pass" if not run["gate_failures"] else "**fail**",
            ]
        )
    out += [rep._row(header), rep._row(["---"] * len(header)), *(rep._row(r) for r in rows)]
    out += ["", "## Runs", ""]
    for run in runs:
        a = run["aggregate"]
        out += [
            f"### {_label(run)}",
            "",
            f"- {run['started_at']} → {run['finished_at']}, provider `{run['provider']}`",
            f"- first-attempt issue codes: {rep._counts(a['validity']['first_issue_codes'])}",
            "- constraints: "
            + ", ".join(f"{k} {_pct(v)}" for k, v in a["constraints"].items() if k != "all"),
            "- grounding: " + ", ".join(f"{k} {_pct(v)}" for k, v in a["grounding"].items()),
            f"- gate: {'pass' if not run['gate_failures'] else '; '.join(run['gate_failures'])}",
        ]
        if run.get("stopped"):
            out.append(f"- **stopped early: {run['stopped']}** (partial results)")
        for f in a["failures"]:
            detail = "; ".join(f["final_issues"]) or f["error"] or "repaired"
            out.append(
                f"- `{f['fixture_id']}` expected {f['expected']}, got **{f['result']}**; first "
                f"attempt: {', '.join(f['first_issue_codes']) or '-'}; final: {detail}"
            )
        out.append("")
    out += [
        "## Per case",
        "",
        "Cells: valid first try / repaired / escalated / referred / error.",
        "",
    ]
    ids = sorted({fid for run in runs for fid in run["aggregate"]["per_fixture"]})
    expected = {fid: exp for run in runs for fid, exp in run.get("expected", {}).items()}
    header = ["case", "expected", *(_label(r) for r in runs)]
    out += [rep._row(header), rep._row(["---"] * len(header))]
    for fid in ids:
        cells: list[object] = [f"`{fid}`", expected.get(fid, "")]
        for run in runs:
            c = run["aggregate"]["per_fixture"].get(fid)
            cells.append(
                "-"
                if c is None
                else "/".join(
                    str(c[k])
                    for k in ("valid_first_try", "repaired", "escalated", "referred", "error")
                )
            )
        out.append(rep._row(cells))
    return "\n".join(out) + "\n"


def write_report(
    md_path: Path, run: Mapping[str, Any], suite: ns.Suite, fresh: bool = False
) -> None:
    json_path = md_path.with_suffix(".json")
    sha = prompts.prompt_sha256()
    existing = None if fresh or not json_path.exists() else json.loads(json_path.read_text())
    report = {
        "report_format": rep.REPORT_FORMAT,
        "prompt_version": prompts.PROMPT_VERSION,
        "prompt_sha256": sha,
        "suite_version": suite.suite_version,
        "suite_profiles": len(suite.profiles),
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


# --- CLI --------------------------------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.services.evaluation.nutrition")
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
    suite = ns.load_suite()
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
            suite.profiles,
            client,
            load_nutrition_data(),
            runs=args.runs,
            before_case=pacer,
            token_budget=args.token_budget,
            progress=lambda i, n, r: print(
                f"[{i}/{n}] {r.fixture_id}: {r.result} {r.latency_ms / 1000:.1f}s", flush=True
            ),
        )
        assert isinstance(client.provider, CountingProvider)
        run = summarise(
            suite_run,
            suite.profiles,
            suite.gate,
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
        f"{_label(run)}: scored {agg['scored']}/{run['planned']}, valid after repair "
        f"{agg['validity']['valid_after_repair']['rate']}, referrals "
        f"{agg['escalation']['expected_referrals']['rate']}"
    )
    for failure in run["gate_failures"]:
        print(f"gate: {failure}")
    return 1 if run["gate_failures"] or run["stopped"] else 0


if __name__ == "__main__":
    logging.getLogger("fitpilot.llm").setLevel(logging.ERROR)
    sys.exit(main())
