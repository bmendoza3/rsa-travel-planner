from argon2 import PasswordHasher
from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import User

DEMO_USERS = [
    ("ana@example.com", "Ana (organizer)"),
    ("beto@example.com", "Beto (editor)"),
    ("carla@example.com", "Carla (viewer)"),
    ("dan@example.com", "Dan (outsider)"),
]
_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except Exception:
        return False


def seed_users(session: Session, password: str) -> None:
    """Idempotent: creates missing demo users (test identities; no identity system is built)."""
    existing = set(session.scalars(select(User.email)))
    pw_hash = hash_password(password)
    for email, name in DEMO_USERS:
        if email not in existing:
            session.add(User(email=email, display_name=name, password_hash=pw_hash))
    session.commit()


def main() -> None:  # pragma: no cover - CLI used by the container entrypoint
    from sqlalchemy import create_engine

    from .config import get_settings

    settings = get_settings()
    engine = create_engine(settings.database_url)
    with Session(engine) as session:
        seed_users(session, settings.seed_password)
    print("demo users ready")  # noqa: T201


if __name__ == "__main__":  # pragma: no cover
    main()
