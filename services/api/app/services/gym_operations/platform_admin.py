"""Appoint a platform admin (M5 S8; ADR-0007, ADR-0016). CLI: `app/scripts/grant_platform_admin.py`.

Roles are never edited by hand in a dashboard: this is how the owner makes his own account platform
admin on the hosted database. The user must have signed in once (so the id is known to the API),
and gym staff are refused: a platform admin manages gyms and gym admins but gets no member data,
so it should be a separate account from any gym role (the demo seed also never demotes one).
The change is audited with the system as actor; a second run changes nothing.
"""

import uuid

from sqlalchemy.orm import Session

from app.models import User, UserRole
from app.services.gym_operations import audit


def grant_platform_admin(db: Session, user_id: uuid.UUID) -> bool:
    """Make `user_id` a platform admin in the caller's transaction. True if anything changed."""
    user = db.get(User, user_id)
    if user is None:
        raise ValueError("no such user: sign in once with this account, then run this again")
    if user.role is UserRole.platform_admin:
        return False
    if user.role is not UserRole.member:
        raise ValueError("this account has a gym role; use a separate account for platform admin")
    before = user.role
    user.role = UserRole.platform_admin
    audit.record(
        db,
        None,
        "user.role_changed",
        "user",
        user.id,
        None,
        {"via": "script", "from_role": before, "to_role": UserRole.platform_admin},
    )
    db.flush()
    return True
