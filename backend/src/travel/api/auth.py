from fastapi import APIRouter, Depends, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..deps import get_session
from ..errors import AppError
from ..models import User
from ..schemas import LoginRequest
from ..security import create_token
from ..seed import hash_password, verify_password

router = APIRouter(prefix="/api/auth")
_DUMMY_HASH = hash_password("dummy-password-for-constant-time")


@router.post("/login")
def login(
    body: LoginRequest,
    request: Request,
    session: Session = Depends(get_session),  # noqa: B008
) -> dict[str, object]:
    settings = request.app.state.settings
    user = session.scalar(select(User).where(func.lower(User.email) == body.email.strip().lower()))
    ok = verify_password(user.password_hash if user else _DUMMY_HASH, body.password)
    if not (user and ok):
        raise AppError(401, "UNAUTHORIZED", "Invalid email or password.")
    return {
        "accessToken": create_token(settings, user.id),
        "tokenType": "bearer",
        "expiresIn": settings.jwt_ttl_seconds,
    }
