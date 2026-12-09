from typing import Any

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..deps import Access, get_session, parse_uuid, require_trip_role
from ..errors import AppError, not_found
from ..models import Document
from ..services.documents import KIND, build_snapshot, file_path, snapshot_hash, verify_file
from ..services.events import publish

router = APIRouter(prefix="/api/trips")


def doc_out(d: Document) -> dict[str, Any]:
    ready = d.status == "ready"
    return {
        "id": str(d.id),
        "tripId": str(d.trip_id),
        "tripVersion": d.trip_version,
        "status": d.status,
        "generatedAt": d.snapshot["generatedAt"],
        "snapshotHash": d.snapshot_hash,
        "fileSize": d.file_size if ready else None,
        "fileSha256": d.file_sha256 if ready else None,
        "downloadUrl": f"/api/trips/{d.trip_id}/documents/{d.id}/download" if ready else None,
        "errorCode": d.error_code if d.status == "failed" else None,
        "errorMessage": d.error_message if d.status == "failed" else None,
        "attempts": d.attempts,
        "createdAt": d.created_at.isoformat(),
        "updatedAt": d.updated_at.isoformat(),
        "completedAt": d.completed_at.isoformat() if d.completed_at else None,
    }


def _load(session: Session, access: Access, document_id: str) -> Document:
    did = parse_uuid(document_id)
    doc = (
        session.scalar(
            select(Document).where(Document.id == did, Document.trip_id == access.trip.id)
        )
        if did
        else None
    )
    if doc is None:
        raise not_found("Document not found.")
    return doc


@router.post("/{trip_id}/documents", status_code=202)
def request_document(
    request: Request,
    access: Access = Depends(require_trip_role("document")),  # noqa: B008
    session: Session = Depends(get_session),  # noqa: B008
) -> dict[str, Any]:
    session.refresh(access.trip)
    active = session.scalar(
        select(Document).where(
            Document.trip_id == access.trip.id,
            Document.trip_version == access.trip.version,
            Document.status.in_(("queued", "generating")),
        )
    )
    if active is not None:
        return doc_out(active)
    snapshot = build_snapshot(session, access.trip, access.role, request.app.state.clock())
    doc = Document(
        trip_id=access.trip.id,
        trip_version=access.trip.version,
        requested_by=access.user.id,
        status="queued",
        snapshot=snapshot,
        snapshot_hash=snapshot_hash(snapshot),
    )
    try:
        with session.begin_nested():
            session.add(doc)
            session.flush()
            publish(session, access.trip.id, "documents", ref=str(doc.id))
            request.app.state.queue.enqueue(
                session, KIND, {"documentId": str(doc.id)}, dedupe_key=f"document:{doc.id}"
            )
        session.commit()
    except IntegrityError:  # a concurrent request created the active document first
        session.rollback()
        existing = session.scalar(
            select(Document).where(
                Document.trip_id == access.trip.id,
                Document.trip_version == access.trip.version,
                Document.status.in_(("queued", "generating")),
            )
        )
        if existing is None:
            raise AppError(409, "CONFLICT", "Please try again.") from None
        return doc_out(existing)
    return doc_out(doc)


@router.get("/{trip_id}/documents")
def list_documents(
    access: Access = Depends(require_trip_role("view")),  # noqa: B008
    session: Session = Depends(get_session),  # noqa: B008
) -> dict[str, Any]:
    rows = session.scalars(
        select(Document).where(Document.trip_id == access.trip.id).order_by(Document.created_at)
    )
    return {"documents": [doc_out(d) for d in rows]}


@router.get("/{trip_id}/documents/{document_id}")
def get_document(
    document_id: str,
    access: Access = Depends(require_trip_role("view")),  # noqa: B008
    session: Session = Depends(get_session),  # noqa: B008
) -> dict[str, Any]:
    return doc_out(_load(session, access, document_id))


@router.post("/{trip_id}/documents/{document_id}/retry", status_code=202)
def retry_document(
    document_id: str,
    request: Request,
    access: Access = Depends(require_trip_role("document")),  # noqa: B008
    session: Session = Depends(get_session),  # noqa: B008
) -> dict[str, Any]:
    doc = _load(session, access, document_id)
    if doc.status != "failed":
        raise AppError(409, "NOT_FAILED", "Only a failed document can be retried.")
    doc.status, doc.attempts, doc.error_code, doc.error_message = "queued", 0, None, None
    doc.file_sha256 = doc.file_size = doc.completed_at = None
    try:
        publish(session, access.trip.id, "documents", ref=str(doc.id))
        request.app.state.queue.enqueue(
            session, KIND, {"documentId": str(doc.id)}, dedupe_key=f"document:{doc.id}"
        )
        session.commit()
    except IntegrityError:
        session.rollback()
        raise AppError(
            409, "CONFLICT", "Another generation for this trip version is active."
        ) from None
    return doc_out(doc)


@router.get("/{trip_id}/documents/{document_id}/download")
def download_document(
    document_id: str,
    request: Request,
    access: Access = Depends(require_trip_role("view")),  # noqa: B008
    session: Session = Depends(get_session),  # noqa: B008
) -> Response:
    doc = _load(session, access, document_id)
    if doc.status != "ready":
        raise AppError(409, "DOCUMENT_NOT_READY", "The document is not ready yet.")
    problem = verify_file(request.app.state.settings.storage_dir, doc)
    if problem is not None:
        doc.status, doc.error_code = "failed", problem
        doc.error_message = "The stored file does not match its record. Regenerate the document."
        publish(session, access.trip.id, "documents", ref=str(doc.id))
        session.commit()
        raise AppError(409, "DOCUMENT_FILE_INVALID", "The stored file is damaged or missing.")
    data = file_path(request.app.state.settings.storage_dir, doc.id).read_bytes()
    name = f"trip-{str(doc.trip_id)[:8]}-v{doc.trip_version}.pdf"
    return Response(
        data,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )
