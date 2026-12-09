"""Booking orchestration: one intent per item, persisted before any provider call."""

import logging
import time
import uuid
from collections.abc import Callable
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from ..models import Booking
from ..providers.client import (
    ProviderBooking,
    ProviderClient,
    ProviderError,
    ProviderRejected,
)
from .events import publish

log = logging.getLogger("travel.bookings")

RECONCILABLE = ("submitting", "unknown", "pending")

OUTCOMES = (
    "confirmed",
    "pending",
    "failed",
    "unknown",
    "unavailable",
    "terms_changed",
    "already_active",
)

NEXT_STEPS: dict[str, list[str]] = {
    "confirmed": [],
    "pending": ["The provider has not finished yet. Check the status again shortly."],
    "failed": ["This option was not booked. Choose another option or try again later."],
    "unavailable": ["This option cannot be booked. Remove it or pick an alternative."],
    "terms_changed": ["The price or terms changed. Review the new terms and confirm to book."],
    "unknown": [
        "We could not confirm whether this was booked. Do not book it again yet.",
        "Check the status: we will reconcile it with the provider.",
    ],
    "already_active": ["This item already has a booking in progress or confirmed."],
}


def money(value: Decimal) -> dict[str, str]:
    return {"amount": f"{value:.2f}", "currency": "USD"}


def booking_out(b: Booking) -> dict[str, Any]:
    """Public view of a booking. Idempotency key and client reference are internal."""
    out: dict[str, Any] = {
        "id": str(b.id),
        "itemId": str(b.item_id) if b.item_id else None,
        "itemTitle": b.item_title,
        "status": b.status,
        "acceptedPrice": money(b.accepted_price) if b.accepted_price is not None else None,
        "acceptedOffer": b.accepted_offer,
        "providerBookingId": b.provider_booking_id,
        "attempts": b.attempts,
        "createdAt": b.created_at.isoformat(),
        "updatedAt": b.updated_at.isoformat(),
        "failure": None,
        "reason": None,
    }
    if b.status == "failed":
        out["failure"] = {"code": b.failure_code, "message": b.failure_message}
    if b.status == "unknown":
        out["reason"] = b.failure_code
    return out


def new_intent(
    trip_id: uuid.UUID,
    checkout_id: uuid.UUID,
    user_id: uuid.UUID,
    item_id: uuid.UUID,
    title: str,
    offer_id: str,
    revision: str,
    price: Decimal,
) -> Booking:
    return Booking(
        trip_id=trip_id,
        checkout_id=checkout_id,
        item_id=item_id,
        item_title=title,
        offer_id=offer_id,
        client_reference=f"trip-{uuid.uuid4().hex}",
        idempotency_key=str(uuid.uuid4()),
        expected_revision=revision,
        expected_price=price,
        status="submitting",
        requested_by=user_id,
    )


def _apply_provider_booking(b: Booking, pb: ProviderBooking) -> None:
    b.status = pb.status
    b.provider_booking_id = pb.id
    b.accepted_offer = pb.offer.model_dump()
    b.accepted_price = Decimal(pb.offer.price.amount)
    if pb.status == "failed":
        failure = pb.failure or {}
        b.failure_code = failure.get("code", "PROVIDER_FAILED")
        b.failure_message = failure.get("message", "The provider could not complete the booking.")
    else:
        b.failure_code = b.failure_message = None


def _fail(b: Booking, code: str, message: str) -> None:
    b.status, b.failure_code, b.failure_message = "failed", code, message


def submit(
    session: Session,
    client: ProviderClient,
    b: Booking,
    max_attempts: int = 3,
    backoff: float = 0.5,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Send the persisted intent; retry indefinite answers with the SAME key and reference.

    Definitive answers (accepted or rejected) stop immediately. If every attempt is indefinite
    the booking becomes `unknown`: it may exist at the provider, so it is neither failed nor
    confirmed. Retrying is safe because the provider replays by Idempotency-Key.
    """
    extras: dict[str, Any] = {}
    outcome = "unknown"
    for attempt in range(1, max_attempts + 1):
        b.attempts += 1
        session.commit()  # the attempt is durable before the call (crash evidence)
        try:
            pb = client.create_booking(
                b.idempotency_key,
                b.client_reference,
                b.offer_id,
                b.expected_revision,
                money(b.expected_price),
            )
        except ProviderRejected as rej:
            outcome = _on_rejected(b, rej, client, extras)
            break
        except ProviderError as exc:
            b.status, b.failure_code, b.failure_message = "unknown", exc.reason, None
            if attempt < max_attempts:
                session.commit()
                sleep(backoff * attempt)
                continue
            outcome = "unknown"
        else:
            _apply_provider_booking(b, pb)
            outcome = pb.status
        break
    publish(session, b.trip_id, "bookings", ref=str(b.id))
    session.commit()
    return {"outcome": outcome, "nextSteps": NEXT_STEPS[outcome], **extras}


def reconcile(
    session: Session,
    client: ProviderClient,
    b: Booking,
    max_attempts: int = 3,
    backoff: float = 0.5,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Bring a non-terminal booking in line with the provider (never touches terminal ones)."""
    if b.status not in RECONCILABLE:
        return {"result": "unchanged", "nextSteps": NEXT_STEPS.get(b.status, [])}
    try:
        pb = client.get_booking_by_reference(b.client_reference)
    except ProviderError as exc:
        if exc.reason == "PROVIDER_BAD_RESPONSE":
            return {"result": "bad_provider_response", "nextSteps": NEXT_STEPS["unknown"]}
        return {"result": "provider_unavailable", "nextSteps": NEXT_STEPS["unknown"]}
    if pb is None:
        # "No visible record" is not proof of absence: replay the same intent (idempotent).
        sent = submit(session, client, b, max_attempts, backoff, sleep)
        return {"result": "resubmitted", "nextSteps": sent["nextSteps"], **_extras(sent)}
    if pb.clientReference != b.client_reference:
        log.error("provider returned a booking for a different reference")
        return {"result": "bad_provider_response", "nextSteps": NEXT_STEPS["unknown"]}
    before = b.status
    _apply_provider_booking(b, pb)
    result = "updated" if b.status != before else "unchanged"
    if result == "updated":
        publish(session, b.trip_id, "bookings", ref=str(b.id))
    session.commit()
    return {"result": result, "nextSteps": NEXT_STEPS[b.status]}


def _extras(sent: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in sent.items() if k not in ("outcome", "nextSteps")}


def _on_rejected(
    b: Booking, rej: ProviderRejected, client: ProviderClient, extras: dict[str, Any]
) -> str:
    if rej.status == 409 and rej.code == "OFFER_CHANGED":
        _fail(b, "OFFER_CHANGED", "The offer changed since you reviewed it.")
        extras["currentTerms"] = _current_terms(client, b.offer_id)
        return "terms_changed"
    if rej.status == 409 and rej.code == "OFFER_UNAVAILABLE":
        _fail(b, "OFFER_UNAVAILABLE", "The offer is no longer available.")
        return "unavailable"
    if rej.status == 404:
        _fail(b, "OFFER_NOT_FOUND", "The provider no longer knows this offer.")
        return "unavailable"
    if rej.status == 429:
        _fail(b, "RATE_LIMITED", "The provider is rate limiting requests. Try again later.")
        return "failed"
    if rej.status == 409:
        # Conflict on key/reference: a booking may already exist. Reconcile, do not guess.
        b.status, b.failure_code, b.failure_message = "unknown", rej.code, None
        return "unknown"
    log.error("provider rejected a booking request (status %s)", rej.status)
    _fail(b, "REQUEST_REJECTED", "The provider rejected the request.")
    return "failed"


def _current_terms(client: ProviderClient, offer_id: str) -> dict[str, Any] | None:
    try:
        offer = client.get_offer(offer_id)
    except ProviderError:
        return None
    if offer is None:
        return None
    return {
        "offerRevision": offer.revision,
        "price": offer.price.model_dump(),
        "validUntil": offer.validUntil,
        "available": offer.available,
    }
