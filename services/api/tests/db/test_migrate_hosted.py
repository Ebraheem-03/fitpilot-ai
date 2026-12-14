"""M5 S8: the hosted-migration step's upgrade, run against the local test database (the guard that
refuses local hosts is bypassed here on purpose; tests/test_deploy_pipeline.py covers it)."""

from app.scripts import migrate_hosted
from app.services.readiness import code_heads


def test_upgrade_reports_the_revision_before_and_after(db_url: str) -> None:
    before, after = migrate_hosted.upgrade(db_url)  # the session fixture already migrated it
    head = ",".join(sorted(code_heads()))
    assert (before, after) == (head, head)
