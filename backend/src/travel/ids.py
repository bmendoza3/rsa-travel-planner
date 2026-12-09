import uuid

import uuid_utils


def new_id() -> uuid.UUID:
    """Time-ordered UUIDv7 (ADR 0001 #20)."""
    return uuid.UUID(str(uuid_utils.uuid7()))
