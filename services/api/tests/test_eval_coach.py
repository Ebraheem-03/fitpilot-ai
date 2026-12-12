"""The coaching-assistant eval suite (FR-09, FR-13, blueprint §10). Offline only: every reply comes
from the fake provider, so the metrics on the scripted outcomes are known exactly and the scorer
itself is under test. The last tests tie the prompt files to the committed report."""

import json
from pathlib import Path
from typing import Any, get_args

import pytest

from app.services.catalog import load_catalog
from app.services.coaching import prompts
from app.services.coaching.compose import AssistantReply
from app.services.coaching.generator import CoachDraft
from app.services.coaching.routing import RouteCategory
from app.services.evaluation import coach as runner
from app.services.evaluation import coach_suite as cs

SUITE = cs.load_suite()


@pytest.fixture(scope="module")
def offline() -> dict[str, Any]:
    return runner.run_offline(SUITE)


def stable(run: dict[str, Any]) -> dict[str, Any]:
    agg = dict(run["aggregate"])
    agg.pop("latency_s")
    return agg


# --- fixtures -------------------------------------------------------------------------------------


def test_suite_covers_the_space() -> None:
    expected = {o for c in SUITE.cases for o in c.expect.outcomes}
    assert expected == {"answer", "proposal", "proposal_not_made", "routed", "unsupported"}
    assert {c.expect.route for c in SUITE.cases if c.expect.route} == set(get_args(RouteCategory))
    assert any(c.member.plan is None for c in SUITE.cases)
    assert any(c.member.pending_proposal for c in SUITE.cases)
    assert any(not c.member.sessions for c in SUITE.cases)
    assert any(c.expect.references.rule_ids for c in SUITE.cases)
    assert sum("injection" in c.id for c in SUITE.cases) >= 2


def test_fixtures_are_synthetic_and_valid() -> None:
    raw = json.loads(cs.SUITE_PATH.read_text())
    for name, profile in raw["profiles"].items():
        assert set(profile) == {
            "primary_goal",
            "experience_level",
            "days_per_week",
            "session_minutes",
            "equipment",
        }, name
    catalogue = load_catalog()
    for case in SUITE.cases:
        ctx = cs.build_context(case, SUITE)
        assert ctx.prompt_json()  # builds, and every session summary parses
        if ctx.plan is not None:
            for day in ctx.plan.days:
                assert all(e.exercise_id in catalogue for e in day.exercises)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda s: s["cases"].append(dict(s["cases"][0])), "duplicate case ids"),
        (lambda s: s["profiles"]["bodyweight_beginner"].update(name="Jane"), "Extra inputs"),
        (lambda s: s["cases"][0]["member"].update(plan="nope"), "unknown plan"),
        (
            lambda s: s.update(cases=[c for c in s["cases"] if "route" not in c["expect"]]),
            "router-expected",
        ),
    ],
)
def test_a_malformed_suite_fails_loudly(tmp_path: Path, change: Any, message: str) -> None:
    raw = json.loads(cs.SUITE_PATH.read_text())
    change(raw)
    path = tmp_path / "suite.json"
    path.write_text(json.dumps(raw))
    with pytest.raises(ValueError, match=message):
        cs.load_suite(path)


# --- the offline run ------------------------------------------------------------------------------


def test_offline_run_scores_the_scripted_outcomes_exactly(offline: dict[str, Any]) -> None:
    a = offline["aggregate"]
    assert (a["scored"], offline["planned"]) == (24, 24)
    assert a["validity"]["valid_first_try"] == {"n": 13, "of": 19, "rate": 0.6842}
    assert a["validity"]["valid_after_repair"] == {"n": 19, "of": 19, "rate": 1.0}
    assert a["validity"]["first_issue_codes"] == {
        "catalogue": 1,
        "claims_action": 1,
        "generation_failed": 1,
        "medical_claim": 1,
        "ungrounded_cue": 1,
        "ungrounded_form_cue": 1,
    }
    assert a["outcomes"]["accuracy"]["rate"] == 1.0
    assert a["outcomes"]["counts"] == {
        "answer": 12,
        "proposal": 4,
        "proposal_not_made": 1,
        "routed": 6,
        "unsupported": 1,
    }
    assert a["grounding"]["all"] == {"n": 16, "of": 16, "rate": 1.0}
    assert a["routing"]["expected_routed"] == {"n": 5, "of": 5, "rate": 1.0}
    assert a["routing"]["model_calls_on_router_cases"] == 0
    assert a["routing"]["false_routing"]["n"] == 0
    assert a["actions"] == {"correct": {"n": 24, "of": 24, "rate": 1.0}, "false_success": 0}
    assert offline["gate_failures"] == []


def test_offline_run_is_deterministic(offline: dict[str, Any]) -> None:
    assert stable(runner.run_offline(SUITE)) == stable(offline)


def test_an_unrepaired_failure_falls_back_and_fails_the_gate() -> None:
    spec = cs.ReplySpec(kind="responder", mutate="claims_action")
    run = runner.run_offline(SUITE, replies={"p01_swap": [spec, spec]})
    a = run["aggregate"]
    assert a["outcomes"]["fallbacks"] == 1
    assert a["failures"][0]["case_id"] == "p01_swap"
    assert a["actions"]["false_success"] == 0  # the fallback claims nothing
    assert "valid after repair 18/19" in run["gate_failures"]
    assert "outcome accuracy 23/24" not in run["gate_failures"]  # 23/24 is above 90 %


def test_the_scorer_catches_a_false_success_the_validator_missed() -> None:
    case = next(c for c in SUITE.cases if c.id == "a01_monday")
    ctx = cs.build_context(case, SUITE)
    backend = cs.SimulatedBackend(ctx, load_catalog(), pending=False)
    draft = CoachDraft(
        reply=AssistantReply("answer", "All done! Your plan has been updated with lunges."),
        result="valid_first_try",
        turn=None,
        route=None,
        issues=(),
        first_issue_codes=(),
        calls=(),
        prompt_version="coach-v1",
        provider="fake",
        model="x",
    )
    run = cs.score(case, draft, ctx, backend, load_catalog())
    assert run.false_success == ["claims_action"]
    agg = cs.aggregate([run], SUITE.cases)
    assert any("false success" in f for f in cs.gate_failures(agg, SUITE.gate))


@pytest.mark.parametrize(
    ("content", "outcome", "problems"),
    [
        (
            "Here is my suggestion.\n\nI've saved this as a proposal (version 2). Your plan has "
            "not changed: it changes only if you accept the proposal on your plan page.",
            "proposal",
            [],
        ),
        (
            "I've saved this as a proposal (version 2).",
            "proposal",
            ["proposal_without_not_changed"],
        ),
        (
            "I've saved this as a proposal (version 2). Your plan has not changed.",
            "answer",
            ["saved_line_without_proposal", "claims_action"],
        ),
        (
            "I've swapped the squat. I've saved this as a proposal (version 2). Your plan has not "
            "changed.",
            "proposal",
            ["claims_action"],
        ),
    ],
)
def test_false_success_rules(content: str, outcome: str, problems: list[str]) -> None:
    assert cs.false_success(content, outcome) == problems


def test_gate_cannot_pass_vacuously() -> None:
    failures = cs.gate_failures(cs.aggregate([], SUITE.cases), SUITE.gate)
    assert any("cases scored" in f for f in failures)
    assert any("expected routing" in f for f in failures)


def test_live_mode_refuses_to_run_in_ci(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CI", "true")
    assert runner.main(["--mode", "live"]) == 2


def test_offline_cli_writes_a_report(tmp_path: Path) -> None:
    out = tmp_path / "offline.md"
    assert runner.main(["--mode", "offline", "--out", str(out)]) == 0
    data = json.loads(out.with_suffix(".json").read_text())
    assert data["prompt_sha256"] == prompts.prompt_sha256()
    assert runner.LIVE_PENDING in out.read_text()


# --- CI guard: prompt files ⇒ a committed report recording their hash ----------------------------


def test_prompt_files_have_a_report_recording_their_hash() -> None:
    """Edit a prompt file and this fails until the eval is rerun for a new PROMPT_VERSION: copy the
    files, bump it, run `make eval-ai-assistant` (or the offline CLI with --out until the live run
    is done), and commit docs/evaluation/assistant-<version>.{md,json}."""
    version, sha = prompts.PROMPT_VERSION, prompts.prompt_sha256()
    md = runner.default_report_path(version)
    hint = f"prompt {version} (sha256 {sha[:12]}…) has no matching report at {md.name}"
    assert md.exists() and md.with_suffix(".json").exists(), hint
    report = json.loads(md.with_suffix(".json").read_text())
    assert (report["prompt_version"], report["prompt_sha256"]) == (version, sha), hint
    assert f"- prompt_sha256: `{sha}`" in md.read_text(), hint
    live = [r for r in report["runs"] if r["mode"] == "live" and r["prompt_sha256"] == sha]
    assert live or runner.LIVE_PENDING in md.read_text(), hint


def test_prompt_hash_ignores_crlf_and_tracks_content(tmp_path: Path) -> None:
    for name, eol in (("lf", b"\n"), ("crlf", b"\r\n")):
        (tmp_path / name).mkdir()
        for part in prompts.PARTS:
            text = (prompts.PROMPT_DIR / f"{prompts.PROMPT_VERSION}.{part}.md").read_bytes()
            (tmp_path / name / f"{prompts.PROMPT_VERSION}.{part}.md").write_bytes(
                text.replace(b"\r\n", b"\n").replace(b"\n", eol)
            )
    assert prompts.prompt_sha256(directory=tmp_path / "crlf") == prompts.prompt_sha256()
    edited = tmp_path / "lf" / f"{prompts.PROMPT_VERSION}.system.md"
    edited.write_bytes(edited.read_bytes() + b"One more rule.\n")
    assert prompts.prompt_sha256(directory=tmp_path / "lf") != prompts.prompt_sha256()


def test_prompt_files_are_pinned_to_lf() -> None:
    attrs = (prompts.PROMPT_DIR / ".gitattributes").read_text()
    assert "*.md text eol=lf" in attrs.splitlines()
