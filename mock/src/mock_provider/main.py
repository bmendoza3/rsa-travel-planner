import os
from datetime import datetime

from .app import create_app

_now = os.environ.get("MOCK_NOW")
app = create_app(
    now=datetime.fromisoformat(_now) if _now else None,
    control_enabled=os.environ.get("MOCK_CONTROL_ENABLED", "false").lower() == "true",
)
