"""M5 S8 (NFR-Portability, FR-13; ADR-0005): the deploy pipeline's own checks.

- the nutrition gate refuses to deploy values still marked "transcribed" (M4 deferral) unless the
  owner overrides it on purpose, and says so in the job summary;
- the hosted-migration step refuses local databases and never prints the URL;
- render.yaml (the Render Blueprint) lists every setting the API reads, keeps secrets out of git
  and boots as valid production Settings;
- `/health` reports the deployed commit so the workflow can wait for the new release.
"""

import json
from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.config import Settings
from app.main import create_app
from app.scripts import migrate_hosted, nutrition_gate

REPO_ROOT = Path(__file__).resolve().parents[3]
# Placeholder credentials, assembled at runtime so no literal DSN with a password sits in the file.
FAKE_PW = "-".join(["not", "a", "password"])


def _dsn(host: str, driver: str = "postgresql", port: str = ":5432") -> str:
    return f"{driver}://postgres.ref:{FAKE_PW}@{host}{port}/postgres"


VERIFIED = "USDA FoodData Central, verified against fdc.nal.usda.gov on 2026-12-20"
TRANSCRIBED = "USDA FoodData Central, transcribed; verify before hosting"


# --- nutrition gate ---------------------------------------------------------------------------


def _table(tmp_path: Path, values_source: object) -> Path:
    path = tmp_path / "ingredients.json"
    body: dict[str, Any] = {"table_version": 1, "ingredients": []}
    if values_source is not None:
        body["values_source"] = values_source
    path.write_text(json.dumps(body))
    return path


@pytest.mark.parametrize(
    ("values_source", "allow", "ok", "overridden"),
    [
        (VERIFIED, False, True, False),
        (TRANSCRIBED, False, False, False),
        ("USDA FDC, TRANSCRIBED", False, False, False),  # any case
        (TRANSCRIBED, True, True, True),
        (VERIFIED, True, True, False),  # nothing to override
        ("", False, False, False),  # missing provenance never passes
        ("", True, True, True),
    ],
)
def test_the_gate_decision(values_source: str, allow: bool, ok: bool, overridden: bool) -> None:
    result = nutrition_gate.evaluate(values_source, allow_unverified=allow)
    assert (result.ok, result.overridden) == (ok, overridden)


def test_the_gate_cli_fails_on_transcribed_values_and_writes_the_summary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    assert nutrition_gate.main(["--table", str(_table(tmp_path, TRANSCRIBED))]) == 1
    assert "::error" in capsys.readouterr().out
    assert "transcribed" in summary.read_text()


def test_the_gate_cli_override_passes_and_is_logged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    table = _table(tmp_path, TRANSCRIBED)
    assert nutrition_gate.main(["--table", str(table), "--allow-unverified"]) == 0
    assert "::warning" in capsys.readouterr().out
    assert "overridden" in summary.read_text().lower()


def test_the_gate_cli_passes_verified_values_without_a_summary_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    assert nutrition_gate.main(["--table", str(_table(tmp_path, VERIFIED))]) == 0


def test_the_gate_cli_fails_when_provenance_is_missing_or_not_text(tmp_path: Path) -> None:
    assert nutrition_gate.main(["--table", str(_table(tmp_path, None))]) == 1
    assert nutrition_gate.main(["--table", str(_table(tmp_path, 3))]) == 1


def test_the_gate_reads_the_real_table_by_default() -> None:
    real = json.loads((REPO_ROOT / "data/nutrition/ingredients.json").read_text())
    expected = "transcribed" not in real["values_source"].lower()
    assert (nutrition_gate.main([]) == 0) is expected


# --- hosted migrations ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "postgresql+psycopg://u:pw@localhost:5432/db",
        "postgresql://u:pw@127.0.0.1/db",
        "postgresql://u:pw@[::1]:5432/db",
        "postgresql://u:pw@db:5432/postgres",
        "postgresql:///db",  # no host = a local socket
        "sqlite:///x.db",
        "not a url",
    ],
)
def test_migrations_refuse_anything_but_a_hosted_postgres(url: str) -> None:
    with pytest.raises(migrate_hosted.RefusedDatabase) as e:
        migrate_hosted.hosted_url(url)
    assert "pw" not in str(e.value)


def test_a_supabase_pooler_url_is_accepted_and_given_the_psycopg_driver() -> None:
    pooler = "aws-0-eu-west-1.pooler.supabase.com"
    assert migrate_hosted.hosted_url(_dsn(pooler)) == _dsn(pooler, "postgresql+psycopg")
    same = _dsn(pooler, "postgresql+psycopg", port="")
    assert migrate_hosted.hosted_url(same) == same


def test_the_migrate_cli_needs_the_variable_and_never_prints_the_url(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("HOSTED_DATABASE_URL", raising=False)
    assert migrate_hosted.main() == 2
    monkeypatch.setenv("HOSTED_DATABASE_URL", _dsn("localhost"))

    def never(url: str) -> tuple[str, str]:
        raise AssertionError("must not migrate a local database")

    monkeypatch.setattr(migrate_hosted, "upgrade", never)
    assert migrate_hosted.main() == 2
    out = capsys.readouterr()
    assert FAKE_PW not in out.out + out.err and "localhost" not in out.out + out.err


def test_the_migrate_cli_prints_revisions_only(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("HOSTED_DATABASE_URL", _dsn("pooler.example.com"))
    monkeypatch.setattr(migrate_hosted, "upgrade", lambda url: ("0010", "0011"))
    assert migrate_hosted.main() == 0
    out = capsys.readouterr().out
    assert "0010" in out and "0011" in out
    assert FAKE_PW not in out and "pooler.example.com" not in out


# --- render.yaml ------------------------------------------------------------------------------

# Settings the Blueprint leaves to the code default on purpose, with the reason.
DEFAULTED_ON_PURPOSE = {
    "ollama_base_url": "Ollama is a local-dev provider; production uses Groq",
    "release": "set by Render itself (RENDER_GIT_COMMIT)",
    "plan_generations_per_day": "abuse limits: the code defaults are the reviewed values",
    "plan_modifications_per_day": "abuse limits: the code defaults are the reviewed values",
    "nutrition_plans_per_day": "abuse limits: the code defaults are the reviewed values",
    "coach_messages_per_day": "abuse limits: the code defaults are the reviewed values",
    "llm_timeout_s": "ADR-0006 call setting, code default",
    "llm_member_daily_token_share": "ADR-0006 per-member cap, code default",
    "chat_purge_interval_s": "ADR-0014 purge cadence, code default (24 h)",
}
SECRETS = {"DATABASE_URL", "GROQ_API_KEY"}
# Project-specific values the owner types in when the Blueprint is created (not secret, not known
# in git).
PROMPTED = {"SUPABASE_URL", "CORS_ORIGINS"}


def _render_service() -> dict[str, Any]:
    blueprint = yaml.safe_load((REPO_ROOT / "render.yaml").read_text())
    services = blueprint["services"]
    assert len(services) == 1
    return dict(services[0])


def _env_vars() -> dict[str, dict[str, Any]]:
    return {e["key"]: e for e in _render_service()["envVars"]}


def _env_name(field: str) -> str:
    alias = Settings.model_fields[field].validation_alias
    choices = getattr(alias, "choices", None)
    return str(choices[0]) if choices else field.upper()


def test_render_yaml_lists_every_setting_the_api_reads() -> None:
    listed = set(_env_vars())
    for field in Settings.model_fields:
        name = _env_name(field)
        if field in DEFAULTED_ON_PURPOSE:
            assert name not in listed, f"{name} is listed but marked as defaulted on purpose"
        else:
            assert name in listed, f"render.yaml is missing {name}"
    known = {_env_name(f) for f in Settings.model_fields}
    assert listed <= known, f"render.yaml sets unknown variables: {listed - known}"


def test_render_yaml_keeps_secrets_and_project_values_out_of_git() -> None:
    env = _env_vars()
    for key in SECRETS | PROMPTED:
        assert env[key] == {"key": key, "sync": False}, key
    for key, entry in env.items():
        if key not in SECRETS | PROMPTED:
            assert set(entry) == {"key", "value"}, key


def test_render_yaml_is_a_free_frankfurt_docker_service_deployed_by_the_workflow() -> None:
    service = _render_service()
    assert service["type"] == "web"
    assert service["runtime"] == "docker"
    assert service["plan"] == "free"
    assert service["region"] == "frankfurt"
    assert service["dockerfilePath"] == "./services/api/Dockerfile"
    assert service["dockerContext"] == "."
    assert service["healthCheckPath"] == "/health/ready"
    # deploys come from deploy.yml after migrations, never straight from a push
    assert service["autoDeployTrigger"] == "off"
    assert (REPO_ROOT / service["dockerfilePath"]).is_file()


def test_render_yaml_values_boot_as_production_settings() -> None:
    env = _env_vars()
    values = {k: str(e["value"]) for k, e in env.items() if "value" in e}
    assert values["FITPILOT_ENV"] == "production"
    assert values["LLM_PROVIDER"] == "groq"
    assert values["LLM_MONTHLY_BUDGET_USD"] == "0"  # paid providers stay refused (ADR-0006)
    fields = {_env_name(f): f for f in Settings.model_fields}
    settings = Settings(  # type: ignore[call-arg]
        **{fields[k]: v for k, v in values.items()},
        database_url=_dsn("pooler.example.com", "postgresql+psycopg"),
        groq_api_key=SecretStr("gsk_x"),
        SUPABASE_URL="https://ref.supabase.co",
        cors_origins="https://fitpilot.vercel.app",
    )
    assert settings.fitpilot_env == "production"
    assert settings.llm_provider == "groq"


def test_render_yaml_llm_settings_match_env_example() -> None:
    example = dict(
        line.split("=", 1)
        for line in (REPO_ROOT / ".env.example").read_text().splitlines()
        if line and not line.startswith("#") and "=" in line
    )
    env = _env_vars()
    for key in (
        "LLM_MODEL",
        "LLM_DAILY_TOKEN_BUDGET",
        "LLM_REASONING_EFFORT",
        "LLM_MAX_COMPLETION_TOKENS",
        "LLM_MAX_RETRY_WAIT_S",
    ):
        assert str(env[key]["value"]) == example[key], key


# --- /health release ---------------------------------------------------------------------------


def test_health_reports_the_deployed_commit_when_the_host_sets_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sha = "0123456789abcdef0123456789abcdef01234567"
    monkeypatch.setenv("RENDER_GIT_COMMIT", sha)
    from app.core.config import get_settings

    get_settings.cache_clear()
    try:
        body = TestClient(create_app()).get("/health").json()
    finally:
        get_settings.cache_clear()
    assert body["release"] == sha


def test_health_reports_no_release_locally(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RENDER_GIT_COMMIT", raising=False)
    monkeypatch.delenv("FITPILOT_RELEASE", raising=False)
    from app.core.config import get_settings

    get_settings.cache_clear()
    try:
        body = TestClient(create_app()).get("/health").json()
    finally:
        get_settings.cache_clear()
    assert body["release"] is None
