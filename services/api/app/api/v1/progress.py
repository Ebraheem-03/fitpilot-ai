"""/progress (FR-10, blueprint §7). Thin: parse, call the service, map domain errors to HTTP.

Everything is the caller's own: nothing here takes a member or session id.

`GET /progress`                      consistency, completion and per-exercise totals (recorded
                                     activity only).
`GET /progress/adjustments`          what the rules would propose now, with the sessions cited.
`POST /progress/adjustments/propose` store those as ONE proposal for the member to accept or
                                     decline (`/training-plans/{id}/confirm|decline`).
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Response, status

from app.api.deps import CurrentUser, DbSession
from app.api.v1.training_plans import error, modification_error
from app.core.config import Settings, get_settings
from app.schemas.plan import TrainingPlanOut
from app.schemas.progress import DEFAULT_WEEKS, WEEKS, AdjustmentSuggestions, ProgressSummary
from app.services.plans import modification
from app.services.plans import service as plans
from app.services.progress import adjustments, summary

router = APIRouter()


@router.get("", response_model=ProgressSummary)
def get_progress(
    user: CurrentUser,
    db: DbSession,
    weeks: Annotated[int, Query(ge=WEEKS[0], le=WEEKS[1])] = DEFAULT_WEEKS,
) -> ProgressSummary:
    """The caller's recorded activity over the last `weeks` weeks (this one included)."""
    return summary.build_progress(db, user, weeks)


@router.get("/adjustments", response_model=AdjustmentSuggestions)
def get_adjustments(user: CurrentUser, db: DbSession) -> AdjustmentSuggestions:
    """What the fixed rules would propose for the caller's current plan, from the sessions they
    recorded against it. Each suggestion cites the sessions used. Nothing is changed by reading.

    `pending` is the rule-based proposal already waiting for their decision, with its citations;
    `blocked` is true while a proposal of any source waits (a new one can't be stored until it is
    accepted or declined)."""
    return adjustments.overview(db, user)


@router.post(
    "/adjustments/propose",
    response_model=TrainingPlanOut,
    status_code=status.HTTP_201_CREATED,
    responses={
        409: {"description": "no_adjustments, proposal_pending"},
        422: {"description": "plan_change_invalid, with the validator's issues"},
        429: {"description": "modification_limit_reached (with Retry-After)"},
    },
)
def propose_adjustments(
    user: CurrentUser,
    db: DbSession,
    settings: Annotated[Settings, Depends(get_settings)],
    response: Response,
) -> Any:
    """Store the current suggestions as ONE proposal (`source: adjustment_rule`, status `proposed`).
    The plan is unchanged until the member accepts it with `POST /training-plans/{id}/confirm`
    (or declines it with `/decline`).

    The server recomputes the suggestions from the caller's own recorded sessions; the request has
    no body. Idempotent without a header: the key is derived from the plan version and the cited
    session ids, so repeating the call replays the stored proposal (200 `Idempotent-Replayed`).
    409 `no_adjustments`: nothing to propose, or the member already declined this evidence."""
    try:
        result = adjustments.propose(db, user, max_per_day=settings.plan_modifications_per_day)
    except adjustments.NoAdjustments as e:
        raise error(
            status.HTTP_409_CONFLICT,
            "no_adjustments",
            "Nothing to adjust yet: the rules need two recorded workouts of the same day.",
        ) from e
    except (plans.PlanNotFound, plans.ProfileRequired, modification.ModificationError) as e:
        raise modification_error(e) from e
    if result.replayed:
        response.status_code = status.HTTP_200_OK
        response.headers["Idempotent-Replayed"] = "true"
    return plans.to_out(result.plan)
