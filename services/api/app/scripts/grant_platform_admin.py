"""Make an account platform admin (M5 S8; ADR-0007).

    cd services/api
    DATABASE_URL=<hosted session-pooler URL> uv run python -m app.scripts.grant_platform_admin \\
        --user <supabase user id> --allow-hosted

The id is the Supabase user id (Authentication > Users). The account must have signed in once.
Refuses unless FITPILOT_ENV is local, test or ci, or `--allow-hosted` is given on purpose.
Prints whether the role changed; nothing else about the user.
"""

import argparse
import sys
import uuid
from collections.abc import Sequence

from app.core.config import get_settings
from app.scripts.seed_demo_gym import RefusedEnvironment, check_environment
from app.services.gym_operations.platform_admin import grant_platform_admin


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Make an account FitPilot platform admin.")
    parser.add_argument("--user", type=uuid.UUID, required=True, help="Supabase user id")
    parser.add_argument("--allow-hosted", action="store_true")
    args = parser.parse_args(argv)
    try:
        check_environment(get_settings().fitpilot_env, args.allow_hosted)
    except RefusedEnvironment as e:
        print(str(e).replace("seed demo data", "grant platform admin"), file=sys.stderr)
        return 2

    from app.core.db import get_db

    for db in get_db():
        try:
            changed = grant_platform_admin(db, args.user)
        except ValueError as e:
            db.rollback()
            print(f"not changed: {e}", file=sys.stderr)
            return 1
        db.commit()
    print("platform admin granted" if changed else "already platform admin; nothing changed")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
