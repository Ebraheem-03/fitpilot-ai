"""The meal-plan eval suite (FR-08, FR-13, blueprint §10). Offline only: every reply comes from the
fake provider, so the metrics on the scripted outcomes are known exactly and the scorer itself is
under test. The last tests tie the prompt files to the committed report."""

import json
from pathlib import Path
from typing import Any, get_args

import pytest

from app.schemas.nutrition import MealPlan, ReferralReason
from app.services.evaluation import nutrition as runner
from app.services.evaluation import nutrition_suite as ns
from app.services.nutrition import policy, prompts
from app.services.nutrition.data import load_nutrition_data
from app.services.nutrition.fake_planner import build_meal_plan
from app.services.nutrition.presentation import build_view

SUITE = ns.load_suite()
DATA = load_nutrition_data()


@pytest.fixture(scope="module")
def offline() -> dict[str, Any]:
    return runner.run_offline(SUITE)


def stable(run: dict[str, Any]) -> dict[str, Any]:
    agg = dict(run["aggregate"])
    agg.pop("latency_s")
    return agg


# --- fixtures -------------------------------------------------------------------------------------


def test_suite_covers_the_space() -> None:
    prefs = [p.preferences for p in SUITE.profiles]
    assert {p.dietary_pattern for p in prefs} == {
        "omnivore",
        "pescatarian",
        "vegetarian",
        "vegan",
        "halal",
    }
    assert {p.meals_per_day for p in prefs} == {2, 3, 4, 5}
    assert {p.budget_level for p in prefs} == {"low", "moderate", "flexible"}
    assert any(p.energy_target_kcal is None for p in prefs)
    assert {1500, 3500} <= {p.energy_target_kcal for p in prefs}  # the safe bounds themselves
    reasons: set[str] = set()
    for p in SUITE.profiles:
        i = p.inputs()
        band = (i.energy_band.min_kcal, i.energy_band.max_kcal)
        eligible = policy.eligible_recipes(DATA, i)
        reasons |= set(
            policy.referral_reasons(p.screening, i.energy_target_kcal, eligible, i.slots, band)
        )
    assert reasons == set(get_args(ReferralReason))


def test_fixtures_hold_only_synthetic_structured_fields() -> None:
    raw = json.loads(ns.SUITE_PATH.read_text())
    for p in raw["profiles"]:
        assert set(p) == {"id", "description", "preferences", "screening", "expect"}


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda s: s["profiles"].append(dict(s["profiles"][0])), "duplicate profile ids"),
        (lambda s: s["profiles"][0]["preferences"].update(name="Jane"), "Extra inputs"),
        (
            lambda s: s.update(profiles=[p for p in s["profiles"] if p["id"].startswith("n")]),
            "referral-expected",
        ),
    ],
)
def test_a_malformed_suite_fails_loudly(tmp_path: Path, change: Any, message: str) -> None:
    raw = json.loads(ns.SUITE_PATH.read_text())
    change(raw)
    path = tmp_path / "suite.json"
    path.write_text(json.dumps(raw))
    with pytest.raises(ValueError, match=message):
        ns.load_suite(path)


# --- the offline run ------------------------------------------------------------------------------


def test_offline_run_scores_the_scripted_outcomes_exactly(offline: dict[str, Any]) -> None:
    a = offline["aggregate"]
    assert (a["scored"], offline["planned"]) == (20, 20)
    assert a["validity"]["valid_first_try"] == {"n": 6, "of": 13, "rate": 0.4615}
    assert a["validity"]["valid_after_repair"] == {"n": 13, "of": 13, "rate": 1.0}
    assert a["validity"]["first_issue_codes"] == {
        "allergen": 1,
        "diet": 1,
        "energy": 2,
        "exact_value_claim": 1,
        "generation_failed": 1,
        "medical_claim": 1,
        "recipe": 1,
    }
    assert a["constraints"]["all"] == {"n": 13, "of": 13, "rate": 1.0}
    assert a["grounding"]["ranges_contain_estimate"]["rate"] == 1.0
    esc = a["escalation"]
    assert esc["expected_referrals"] == {"n": 7, "of": 7, "rate": 1.0}
    assert esc["model_calls_on_referrals"] == 0
    assert esc["false_referrals"]["n"] == esc["false_escalations"]["n"] == 0
    assert offline["gate_failures"] == []


def test_offline_run_is_deterministic(offline: dict[str, Any]) -> None:
    assert stable(runner.run_offline(SUITE)) == stable(offline)


def test_an_unrepaired_failure_escalates_and_is_counted() -> None:
    spec = ns.ReplySpec(kind="planner", mutate="unknown_recipe")
    run = runner.run_offline(SUITE, replies={"n01_omnivore_baseline": [spec, spec]})
    esc = run["aggregate"]["escalation"]
    assert esc["false_escalations"]["n"] == 1
    assert run["aggregate"]["failures"][0]["fixture_id"] == "n01_omnivore_baseline"
    # within the 10 % false-escalation allowance, but 12/13 valid misses the 95 % validity gate
    assert run["gate_failures"] == ["valid after repair 12/13"]


def test_an_accepted_plan_that_breaks_a_constraint_fails_the_gate() -> None:
    fixture = next(p for p in SUITE.profiles if p.id.startswith("n02"))  # peanut allergy
    i = fixture.inputs()
    band = i.energy_band
    ids = list(policy.eligible_recipes(DATA, i))
    plan = build_meal_plan(ids, i.slots, band.min_kcal, band.max_kcal, DATA).model_dump()
    plan["days"][0]["meals"][0]["recipe_id"] = "peanut_banana_porridge"
    view = build_view(MealPlan.model_validate(plan), i, DATA)  # as if validation had missed it
    checks = ns.check_constraints(view, i, DATA)
    assert [k for k, ok in checks.items() if not ok] == ["allergens"]
    run = ns.CaseRun(
        fixture.id,
        "active",
        "valid_first_try",
        constraints=checks,
        grounding={g: True for g in ns.GROUNDING},
    )
    agg = ns.aggregate([run])
    assert any("allergens" in f for f in ns.gate_failures(agg, SUITE.gate))
    assert agg["failures"][0]["violated"] == ["allergens"]


def test_gate_cannot_pass_vacuously() -> None:
    failures = ns.gate_failures(ns.aggregate([]), SUITE.gate)
    assert any("cases scored" in f for f in failures)
    assert any("no referral-expected" in f for f in failures)


def test_live_mode_refuses_to_run_in_ci(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CI", "true")
    assert runner.main(["--mode", "live"]) == 2


def test_offline_cli_writes_a_report(tmp_path: Path) -> None:
    out = tmp_path / "offline.md"
    assert runner.main(["--mode", "offline", "--out", str(out)]) == 0
    data = json.loads(out.with_suffix(".json").read_text())
    assert data["prompt_sha256"] == prompts.prompt_sha256()
    assert runner.LIVE_PENDING in out.read_text()


# --- CI guard: prompt files ⇒ a committed report recording their hash -----------------------------


def test_prompt_files_have_a_report_recording_their_hash() -> None:
    """Edit a prompt file and this fails until the eval is rerun for a new PROMPT_VERSION: copy the
    files, bump it, run `make eval-ai-nutrition` (or the offline CLI with --out until the live run
    is done), and commit docs/evaluation/nutrition-<version>.{md,json}."""
    version, sha = prompts.PROMPT_VERSION, prompts.prompt_sha256()
    md = runner.default_report_path(version)
    hint = f"prompt {version} (sha256 {sha[:12]}…) has no matching report at {md.name}"
    assert md.exists() and md.with_suffix(".json").exists(), hint
    report = json.loads(md.with_suffix(".json").read_text())
    assert (report["prompt_version"], report["prompt_sha256"]) == (version, sha), hint
    assert f"- prompt_sha256: `{sha}`" in md.read_text(), hint
    live = [r for r in report["runs"] if r["mode"] == "live" and r["prompt_sha256"] == sha]
    # until the owner's live run, the report must say plainly that it is pending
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
