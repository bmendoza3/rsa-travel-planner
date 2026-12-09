"""checkouts, bookings

Revision ID: 0003
Revises: 0002
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0003"
down_revision = "0002"

UUID = postgresql.UUID(as_uuid=True)


def upgrade() -> None:
    op.create_table(
        "checkouts",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("trip_id", UUID, sa.ForeignKey("trips.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", UUID, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("item_count", sa.Integer, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_table(
        "bookings",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("trip_id", UUID, sa.ForeignKey("trips.id", ondelete="CASCADE"), nullable=False),
        sa.Column(
            "checkout_id", UUID, sa.ForeignKey("checkouts.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "item_id", UUID, sa.ForeignKey("itinerary_items.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("item_title", sa.Text, nullable=False),
        sa.Column("offer_id", sa.String(128), nullable=False),
        sa.Column("client_reference", sa.String(128), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("expected_revision", sa.String(256), nullable=False),
        sa.Column("expected_price", sa.Numeric(12, 2), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("failure_code", sa.String(64)),
        sa.Column("failure_message", sa.Text),
        sa.Column("provider_booking_id", sa.String(128)),
        sa.Column("accepted_offer", postgresql.JSONB),
        sa.Column("accepted_price", sa.Numeric(12, 2)),
        sa.Column("attempts", sa.Integer, nullable=False, server_default="0"),
        sa.Column("requested_by", UUID, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint("client_reference", name="uq_bookings_client_reference"),
        sa.CheckConstraint(
            "status IN ('submitting','pending','confirmed','failed','unknown')",
            name="ck_bookings_status",
        ),
    )
    op.create_index(
        "uq_bookings_active_item",
        "bookings",
        ["item_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('submitting','pending','confirmed','unknown')"),
    )
    op.create_index("ix_bookings_trip", "bookings", ["trip_id"])


def downgrade() -> None:
    op.drop_table("bookings")
    op.drop_table("checkouts")
