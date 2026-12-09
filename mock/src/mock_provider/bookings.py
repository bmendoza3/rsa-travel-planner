"""Durable booking store (SQLite) with the provider's idempotency and reference rules."""

import hashlib
import json
import sqlite3
import threading
import uuid
from dataclasses import dataclass
from typing import Any

_SCHEMA = """
CREATE TABLE IF NOT EXISTS bookings (
  id TEXT PRIMARY KEY, caller TEXT NOT NULL, client_reference TEXT NOT NULL,
  offer TEXT NOT NULL, provider_id TEXT NOT NULL, status TEXT NOT NULL, failure TEXT,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
  UNIQUE (caller, client_reference)
);
CREATE TABLE IF NOT EXISTS idempotency (
  caller TEXT NOT NULL, key TEXT NOT NULL, body_hash TEXT NOT NULL,
  booking_id TEXT NOT NULL REFERENCES bookings(id),
  PRIMARY KEY (caller, key)
);
"""

DEFAULT_FAILURE = {"code": "SUPPLIER_REJECTED", "message": "The supplier rejected the booking."}


def caller_of(token: str) -> str:
    """Caller identity: hash of the bearer, so the raw token is never stored."""
    return hashlib.sha256(token.encode()).hexdigest()


def body_hash(body: dict[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


@dataclass(frozen=True)
class Replay:
    booking: dict[str, Any]


@dataclass(frozen=True)
class Conflict:
    code: str


def _row_to_booking(row: sqlite3.Row) -> dict[str, Any]:
    booking: dict[str, Any] = {
        "id": row["id"],
        "clientReference": row["client_reference"],
        "offer": json.loads(row["offer"]),
        "status": row["status"],
        "createdAt": row["created_at"],
        "updatedAt": row["updated_at"],
    }
    if row["failure"]:
        booking["failure"] = json.loads(row["failure"])
    return booking


class BookingStore:
    def __init__(self, path: str) -> None:
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.executescript(_SCHEMA)
        self.lock = threading.RLock()

    def reset(self) -> None:
        with self.lock:
            self._db.executescript("DELETE FROM idempotency; DELETE FROM bookings;")

    def prior(self, caller: str, key: str, digest: str, reference: str) -> Replay | Conflict | None:
        """Idempotency first, then reference uniqueness. None means a new booking may be made."""
        with self.lock:
            row = self._db.execute(
                "SELECT b.*, i.body_hash FROM idempotency i JOIN bookings b ON b.id = i.booking_id "
                "WHERE i.caller = ? AND i.key = ?",
                (caller, key),
            ).fetchone()
            if row is not None:
                if row["body_hash"] == digest:
                    return Replay(_row_to_booking(row))
                return Conflict("IDEMPOTENCY_CONFLICT")
            taken = self._db.execute(
                "SELECT 1 FROM bookings WHERE caller = ? AND client_reference = ?",
                (caller, reference),
            ).fetchone()
            return Conflict("REFERENCE_CONFLICT") if taken else None

    def create(
        self,
        caller: str,
        key: str,
        digest: str,
        reference: str,
        offer: dict[str, Any],
        status: str,
        failure: dict[str, str] | None,
        now: str,
    ) -> dict[str, Any]:
        booking_id = f"bk-{uuid.uuid4().hex[:16]}"
        with self.lock:
            self._db.execute("BEGIN")
            try:
                self._db.execute(
                    "INSERT INTO bookings VALUES (?,?,?,?,?,?,?,?,?)",
                    (
                        booking_id,
                        caller,
                        reference,
                        json.dumps(offer),
                        offer["providerId"],
                        status,
                        json.dumps(failure) if failure else None,
                        now,
                        now,
                    ),
                )
                self._db.execute(
                    "INSERT INTO idempotency VALUES (?,?,?,?)", (caller, key, digest, booking_id)
                )
                self._db.execute("COMMIT")
            except sqlite3.Error:
                self._db.execute("ROLLBACK")
                raise
            return self.get(caller, booking_id) or {}

    def get(self, caller: str, booking_id: str) -> dict[str, Any] | None:
        with self.lock:
            row = self._db.execute(
                "SELECT * FROM bookings WHERE id = ? AND caller = ?", (booking_id, caller)
            ).fetchone()
        return _row_to_booking(row) if row else None

    def get_by_reference(self, caller: str, reference: str) -> dict[str, Any] | None:
        with self.lock:
            row = self._db.execute(
                "SELECT * FROM bookings WHERE client_reference = ? AND caller = ?",
                (reference, caller),
            ).fetchone()
        return _row_to_booking(row) if row else None

    def resolve(
        self, outcome: str, failure: dict[str, str] | None, now: str, booking_id: str | None
    ) -> str:
        """Pending -> confirmed/failed. Returns 'ok', 'not_found' or 'terminal'."""
        with self.lock:
            if booking_id is None:
                self._db.execute(
                    "UPDATE bookings SET status = ?, failure = ?, updated_at = ? "
                    "WHERE status = 'pending'",
                    (outcome, json.dumps(failure) if failure else None, now),
                )
                return "ok"
            row = self._db.execute(
                "SELECT status FROM bookings WHERE id = ?", (booking_id,)
            ).fetchone()
            if row is None:
                return "not_found"
            if row["status"] != "pending":
                return "terminal"
            self._db.execute(
                "UPDATE bookings SET status = ?, failure = ?, updated_at = ? WHERE id = ?",
                (outcome, json.dumps(failure) if failure else None, now, booking_id),
            )
            return "ok"
