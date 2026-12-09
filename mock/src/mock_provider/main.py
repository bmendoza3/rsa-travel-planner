import os
from datetime import datetime
from pathlib import Path

from .app import create_app

_now = os.environ.get("MOCK_NOW")
# Bookings persist across restarts in this file (SQLite); ":memory:" disables persistence.
_db = os.environ.get("MOCK_DB_PATH", "./mock-data/bookings.sqlite3")
if _db != ":memory:":
    Path(_db).parent.mkdir(parents=True, exist_ok=True)
app = create_app(
    now=datetime.fromisoformat(_now) if _now else None,
    control_enabled=os.environ.get("MOCK_CONTROL_ENABLED", "false").lower() == "true",
    db_path=_db,
)
