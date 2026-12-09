"""Trip documents: frozen snapshot, PDF rendering, atomic storage and integrity checks."""

import hashlib
import json
import logging
import os
import uuid
from datetime import datetime
from io import BytesIO
from pathlib import Path
from typing import Any, Protocol

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Booking, Document, ItineraryItem, Trip
from ..serializers import item_out, trip_out
from .bookings import booking_out
from .budget import compute_budget
from .events import publish

log = logging.getLogger("travel.documents")

MAX_DOCUMENT_ATTEMPTS = 3
KIND = "document.generate"
STATUS_LABEL = {
    "confirmed": "Confirmed",
    "pending": "Pending",
    "unknown": "Unknown (unconfirmed - do not assume booked)",
    "failed": "Failed",
    "submitting": "Submitting",
}


class DocumentRenderer(Protocol):
    def render(self, snapshot: dict[str, Any]) -> bytes: ...


def canonical(data: Any) -> bytes:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), default=str).encode()


def build_snapshot(session: Session, trip: Trip, role: str, now: datetime) -> dict[str, Any]:
    """Everything the document will say, captured once; rendering never reads live data."""
    items = session.scalars(
        select(ItineraryItem)
        .where(ItineraryItem.trip_id == trip.id)
        .order_by(ItineraryItem.position)
    ).all()
    bookings = session.scalars(
        select(Booking).where(Booking.trip_id == trip.id).order_by(Booking.created_at)
    ).all()
    return {
        "generatedAt": now.isoformat(),
        "tripVersion": trip.version,
        "trip": trip_out(trip, role),
        "itinerary": [item_out(i) for i in items],
        "bookings": [booking_out(b) for b in bookings],
        "budget": compute_budget(session, trip),
    }


def snapshot_hash(snapshot: dict[str, Any]) -> str:
    return hashlib.sha256(canonical(snapshot)).hexdigest()


def _escape(value: str) -> str:
    return value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _p(text: object, style: Any) -> Paragraph:
    return Paragraph(_escape(str(text)), style)  # user/provider text is never parsed as markup


class ReportLabRenderer:
    """Deterministic PDF (invariant mode: same snapshot, same bytes)."""

    def render(self, snapshot: dict[str, Any]) -> bytes:
        styles = getSampleStyleSheet()
        body, small, h1, h2 = (
            styles["BodyText"],
            styles["BodyText"],
            styles["Title"],
            styles["Heading2"],
        )
        small = styles["Italic"]
        trip, budget = snapshot["trip"], snapshot["budget"]
        digest = snapshot_hash(snapshot)
        story: list[Any] = [
            _p(trip["name"], h1),
            _p(f"{', '.join(trip['destinations'])} | {trip['startsOn']} to {trip['endsOn']}", body),
            _p(
                f"As of {snapshot['generatedAt']} (trip version {snapshot['tripVersion']}). "
                f"Snapshot {digest[:12]}.",
                small,
            ),
            Spacer(1, 12),
            _p("Itinerary", h2),
        ]
        cell = styles["BodyText"]
        rows: list[list[Any]] = [["#", "Item", "When", "Price (USD)"]]
        for i in snapshot["itinerary"]:
            rows.append(
                [
                    _p(i["position"], cell),
                    _p(f"{i['title']} ({i['category']})", cell),
                    _p(f"{i['startsAt'][:16]} - {i['endsAt'][:16]}", cell),
                    _p(i["price"]["amount"], cell),
                ]
            )
        if len(rows) == 1:
            story.append(_p("No items yet.", body))
        else:
            story.append(self._table(rows, [24, 230, 150, 70]))
        story += [Spacer(1, 12), _p("Costs", h2)]
        for line in budget["lines"]:
            kind = "confirmed" if line["kind"] == "confirmed" else "estimate"
            status = f" - booking {line['bookingStatus']}" if line.get("bookingStatus") else ""
            story.append(
                _p(f"{line['title']}: {line['amount']['amount']} USD ({kind}{status})", body)
            )
        story += [
            _p(f"Confirmed total: {budget['confirmedTotal']['amount']} USD", body),
            _p(f"Estimated total: {budget['estimatedTotal']['amount']} USD", body),
            _p(f"Total: {budget['total']['amount']} USD", body),
            _p(
                f"Budget: {budget['budget']['amount']} USD; "
                f"remaining {budget['remaining']['amount']} USD ({budget['status']}).",
                body,
            ),
            Spacer(1, 12),
            _p("Bookings", h2),
        ]
        if not snapshot["bookings"]:
            story.append(_p("No bookings requested.", body))
        for b in snapshot["bookings"]:
            label = STATUS_LABEL.get(b["status"], b["status"])
            extra = ""
            if b["status"] == "failed" and b.get("failure"):
                extra = f" - {b['failure']['code']}: {b['failure']['message']}"
            story.append(_p(f"{b['itemTitle']}: {label}{extra}", body))
        story += [
            Spacer(1, 12),
            _p(
                "Prices are quotes, not guaranteed until the provider confirms a booking. "
                "Estimates are not confirmed prices. Pending or unknown bookings are unresolved.",
                small,
            ),
        ]
        buffer = BytesIO()
        SimpleDocTemplate(
            buffer, pagesize=A4, title=str(trip["name"])[:100], author="Travel planner", invariant=1
        ).build(story)
        return buffer.getvalue()

    @staticmethod
    def _table(rows: list[list[Any]], widths: list[int]) -> Table:
        table = Table(rows, colWidths=widths, repeatRows=1)
        table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
                    ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ]
            )
        )
        return table


def documents_dir(storage_dir: str) -> Path:
    path = Path(storage_dir).resolve() / "documents"
    path.mkdir(parents=True, exist_ok=True)
    return path


def file_path(storage_dir: str, document_id: uuid.UUID) -> Path:
    return documents_dir(storage_dir) / f"{document_id}.pdf"  # built from our UUID only


def write_atomically(path: Path, data: bytes) -> None:
    """Temp file + fsync + rename: readers never see a partial file."""
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    with tmp.open("wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)


def verify_file(storage_dir: str, doc: Document) -> str | None:
    """Return None if the stored file matches its record, else FILE_MISSING / FILE_CORRUPT."""
    path = file_path(storage_dir, doc.id)
    if not path.is_file():
        return "FILE_MISSING"
    data = path.read_bytes()
    if len(data) != doc.file_size or hashlib.sha256(data).hexdigest() != doc.file_sha256:
        return "FILE_CORRUPT"
    return None


def generate_document_job(session: Session, payload: dict[str, Any], ctx: Any) -> None:
    """Idempotent handler: a finished document is left alone; re-runs overwrite atomically."""
    doc_id = uuid.UUID(payload["documentId"])
    doc = session.scalar(select(Document).where(Document.id == doc_id).with_for_update())
    if doc is None or doc.status == "ready":
        return
    doc.status, doc.attempts = "generating", doc.attempts + 1
    publish(session, doc.trip_id, "documents", ref=str(doc.id))
    session.commit()
    renderer: DocumentRenderer = ctx.renderer or ReportLabRenderer()
    try:
        data = renderer.render(doc.snapshot)
        write_atomically(file_path(ctx.settings.storage_dir, doc.id), data)
    except Exception as exc:
        log.exception("document %s generation failed", doc.id)
        doc.error_code, doc.error_message = "RENDER_FAILED", "The document could not be generated."
        if doc.attempts >= MAX_DOCUMENT_ATTEMPTS:
            doc.status = "failed"
            publish(session, doc.trip_id, "documents", ref=str(doc.id))
            session.commit()
            return
        doc.status = "queued"
        session.commit()
        raise RuntimeError("render failed; will retry") from exc
    doc.file_sha256, doc.file_size = hashlib.sha256(data).hexdigest(), len(data)
    doc.status, doc.error_code, doc.error_message = "ready", None, None
    doc.completed_at = ctx.clock()
    publish(session, doc.trip_id, "documents", ref=str(doc.id))
    session.commit()
