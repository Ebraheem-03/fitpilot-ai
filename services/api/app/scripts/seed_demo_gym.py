"""Seed the demo gym (local, e2e and CI only; M5 S1, FR-11).

    cd services/api
    FITPILOT_ENV=local uv run python -m app.scripts.seed_demo_gym \\
        --admin <uuid> [--trainer <uuid> ...] [--member <uuid> ...]

The ids are Supabase user ids (`sub`); a user that hasn't signed in yet is provisioned like the
API would. Idempotent: running it again changes nothing. Refuses to run unless FITPILOT_ENV is
local, test or ci; `--allow-hosted` overrides that for a deliberate seed of a hosted database.
Prints the gym id and join code; nothing else about the users.
"""

import argparse
import sys
import uuid
from collections.abc import Sequence

from app.core.config import get_settings
from app.services.gym_operations.demo_seed import seed_demo_gym

SEED_ENVS = frozenset({"local", "test", "ci"})


class RefusedEnvironment(Exception):
    pass


def check_environment(fitpilot_env: str, allow_hosted: bool) -> None:
    if fitpilot_env not in SEED_ENVS and not allow_hosted:
        raise RefusedEnvironment(
            f"refusing to seed demo data with FITPILOT_ENV={fitpilot_env!r}; it runs only in "
            f"{', '.join(sorted(SEED_ENVS))} (pass --allow-hosted to seed a hosted database "
            "on purpose)"
        )


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Seed the FitPilot demo gym.")
    parser.add_argument("--admin", type=uuid.UUID, required=True, help="user id of the gym admin")
    parser.add_argument("--trainer", type=uuid.UUID, action="append", default=[])
    parser.add_argument("--member", type=uuid.UUID, action="append", default=[])
    parser.add_argument("--allow-hosted", action="store_true")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        check_environment(get_settings().fitpilot_env, args.allow_hosted)
    except RefusedEnvironment as e:
        print(e, file=sys.stderr)
        return 2

    from app.core.db import get_db

    for db in get_db():
        try:
            result = seed_demo_gym(
                db, admin_id=args.admin, trainer_ids=args.trainer, member_ids=args.member
            )
        except ValueError as e:
            db.rollback()
            print(f"not seeded: {e}", file=sys.stderr)
            return 1
        db.commit()
    print(f"demo gym {result.gym_id} join code {result.join_code} ({result.audit_events} changes)")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
