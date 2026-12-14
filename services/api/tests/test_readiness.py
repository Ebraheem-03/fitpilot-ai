"""M5 S0: readiness without a database, and where the API finds its data in a container."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core import paths
from app.core.db import get_db
from app.main import app
from app.services import readiness

REPO_ROOT = Path(__file__).resolve().parents[3]


def test_not_ready_when_db_is_unreachable() -> None:
    # Nothing listens on port 1; the password must never show up in the answer.
    engine = create_engine(
        "postgresql+psycopg://fitpilot:s3cret-pw@127.0.0.1:1/fitpilot",
        connect_args={"connect_timeout": 2},
    )

    def unreachable_db() -> Iterator[Session]:
        with Session(bind=engine) as session:
            yield session

    app.dependency_overrides[get_db] = unreachable_db
    try:
        r = TestClient(app).get("/health/ready")
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
    assert r.status_code == 503
    assert r.json() == {"status": "not_ready", "reason": "database_unreachable"}
    assert "s3cret" not in r.text and "127.0.0.1" not in r.text


def test_liveness_does_not_touch_the_db() -> None:
    def no_db() -> Iterator[Session]:
        raise AssertionError("/health must not open a DB session")
        yield  # pragma: no cover

    app.dependency_overrides[get_db] = no_db
    try:
        assert TestClient(app).get("/health").status_code == 200
    finally:
        app.dependency_overrides.clear()


def test_data_root_defaults_to_the_repo_data_dir(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FITPILOT_DATA_DIR", raising=False)
    assert paths.data_root() == REPO_ROOT / "data"


def test_data_root_honours_the_env_var(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("FITPILOT_DATA_DIR", str(tmp_path))
    assert paths.data_root() == tmp_path


def test_runtime_data_is_read_from_the_data_root() -> None:
    from app.schemas.cue_rules import CUE_RULES_PATH
    from app.services.catalog import CATALOG_DIR
    from app.services.nutrition.data import DATA_DIR

    assert CATALOG_DIR == paths.DATA_ROOT / "exercise-catalog"
    assert CUE_RULES_PATH == paths.DATA_ROOT / "exercise-catalog" / "_schema" / "cue-rules.json"
    assert DATA_DIR == paths.DATA_ROOT / "nutrition"


def test_startup_loads_catalogue_and_nutrition_data() -> None:
    # The lifespan validates the data, so a container without it fails at boot, not mid-request.
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200


def test_startup_fails_without_runtime_data(monkeypatch: pytest.MonkeyPatch) -> None:
    def missing() -> None:
        raise FileNotFoundError("exercise-catalog")

    monkeypatch.setattr(readiness, "load_runtime_data", missing)
    with pytest.raises(FileNotFoundError), TestClient(app):
        pass
