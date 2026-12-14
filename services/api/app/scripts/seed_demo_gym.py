"""Seed the demo gym (local, e2e and CI only; M5 S1, FR-11).

    cd services/api
    FITPILOT_ENV=local uv run python -m app.scripts.seed_demo_gym \\
        --admin <uuid> [--trainer <uuid> ...] [--member <uuid> ...]

The ids are Supabase user ids (`sub`); a user that hasn't signed in yet is provisioned like the
API would. Idempotent: running it again changes nothing. Refuses to run unless FITPILOT_ENV is
local, test or ci; `--allow-hosted` overrides that for a deliberate seed of a hosted database.
Prints the gym id and join code; nothing else about the users.

Hosted runs (`--allow-hosted`, or any FITPILOT_ENV other than local/test/ci) never record sharing
consent and refuse `--member` altogether: on a hosted database the members are real people, who
join with the gym's join code and give consent themselves. Local, test and CI runs record consent
for the demo members they create, for dev convenience (those accounts are throwaway test users).

Errors print the exception type only for anything unexpected: a database error can carry the
pooler host and user, and the hosted-admin workflow's log is public.
Exit codes: 0 seeded (or nothing to change), 1 refused by a rule or failed, 2 refused environment.
"""

import argparse
import sys
import uuid
from collections.abc import Sequence

from app.core.config import get_settings
from app.services.gym_operations.demo_seed import SeedResult, seed_demo_gym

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


def is_hosted(fitpilot_env: str, allow_hosted: bool) -> bool:
    return allow_hosted or fitpilot_env not in SEED_ENVS


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    env = get_settings().fitpilot_env
    try:
        check_environment(env, args.allow_hosted)
    except RefusedEnvironment as e:
        print(e, file=sys.stderr)
        return 2
    hosted = is_hosted(env, args.allow_hosted)
    if hosted and args.member:
        print(
            "refusing --member on a hosted database: members join with the gym's join code and "
            "agree to share their training themselves; the seed never gives consent for them",
            file=sys.stderr,
        )
        return 2

    try:
        result = _seed(args, member_sharing_consent=not hosted)
    except ValueError as e:  # our own rule messages: no ids, no connection details
        print(f"not seeded: {e}", file=sys.stderr)
        return 1
    except Exception as e:  # the text may contain the DSN: print the type only
        print(f"seed failed ({type(e).__name__})", file=sys.stderr)
        return 1
    print(f"demo gym {result.gym_id} join code {result.join_code} ({result.audit_events} changes)")
    return 0


def _seed(args: argparse.Namespace, *, member_sharing_consent: bool) -> SeedResult:
    from app.core.db import get_db

    sessions = get_db()
    db = next(sessions)
    try:
        result = seed_demo_gym(
            db,
            admin_id=args.admin,
            trainer_ids=args.trainer,
            member_ids=args.member,
            member_sharing_consent=member_sharing_consent,
        )
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        sessions.close()
    return result


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
