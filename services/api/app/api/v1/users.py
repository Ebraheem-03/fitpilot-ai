import uuid

from fastapi import APIRouter, Response, status
from pydantic import BaseModel

from app.api.deps import CurrentUser, DbSession
from app.api.limits import limited_route
from app.models import UserRole
from app.schemas.account import AccountDeletionRequest, AccountExport
from app.services import account

# The only body here is {"confirm": "DELETE"}.
router = APIRouter(route_class=limited_route(256))


class MeOut(BaseModel):
    id: uuid.UUID
    role: UserRole


@router.get("/me", response_model=MeOut)
def read_me(user: CurrentUser) -> MeOut:
    """The caller's own id + app role (ADR-0007). The web shell uses it to choose navigation;
    every endpoint still enforces its own role check."""
    return MeOut(id=user.id, role=user.role)


@router.get("/me/export", response_model=AccountExport)
def export_me(user: CurrentUser, db: DbSession, response: Response) -> AccountExport:
    """Everything FitPilot's database holds about the caller, as one JSON document (FR-01)."""
    response.headers["Cache-Control"] = "no-store"
    response.headers["Content-Disposition"] = 'attachment; filename="fitpilot-export.json"'
    return account.export(db, user)


@router.delete("/me", status_code=status.HTTP_204_NO_CONTENT)
def delete_me(body: AccountDeletionRequest, user: CurrentUser, db: DbSession) -> Response:
    """Delete the caller's account and all their data (FR-01). Needs `{"confirm": "DELETE"}`.
    Afterwards any token for this account gets 403 `account_deleted`."""
    account.delete_account(db, user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
