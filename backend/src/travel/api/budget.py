from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..deps import Access, get_session, require_trip_role
from ..services.budget import compute_budget

router = APIRouter(prefix="/api/trips")


@router.get("/{trip_id}/budget")
def get_budget(
    access: Access = Depends(require_trip_role("view")),  # noqa: B008
    session: Session = Depends(get_session),  # noqa: B008
) -> dict[str, Any]:
    return compute_budget(session, access.trip)
