"""jobs, documents; bookings.updated_at maintained on update

Revision ID: 0004
Revises: 0003
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0004"
down_revision = "0003"

UUID = postgresql.UUID(as_uuid=True)


def upgrade() -> None:
    op.create_table(
        "jobs",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("kind", sa.String(64), nullable=False),
        sa.Column("payload", postgresql.JSONB, nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("attempts", sa.Integer, nullable=False),
        sa.Column("max_attempts", sa.Integer, nullable=False),
        sa.Column("run_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("leased_until", sa.DateTime(timezone=True)),
        sa.Column("locked_by", sa.String(128)),
        sa.Column("last_error", sa.Text),
        sa.Column("dedupe_key", sa.String(200)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status IN ('queued','running','done','dead')", name="ck_jobs_status"),
    )
    op.create_index(
        "uq_jobs_active_dedupe",
        "jobs",
        ["dedupe_key"],
        unique=True,
        postgresql_where=sa.text("dedupe_key IS NOT NULL AND status IN ('queued','running')"),
    )
    op.create_index("ix_jobs_claim", "jobs", ["status", "run_at"])
    op.create_table(
        "documents",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("trip_id", UUID, sa.ForeignKey("trips.id", ondelete="CASCADE"), nullable=False),
        sa.Column("trip_version", sa.Integer, nullable=False),
        sa.Column("requested_by", UUID, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("snapshot", postgresql.JSONB, nullable=False),
        sa.Column("snapshot_hash", sa.String(64), nullable=False),
        sa.Column("file_sha256", sa.String(64)),
        sa.Column("file_size", sa.Integer),
        sa.Column("error_code", sa.String(64)),
        sa.Column("error_message", sa.Text),
        sa.Column("attempts", sa.Integer, nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "status IN ('queued','generating','ready','failed')", name="ck_documents_status"
        ),
    )
    op.create_index(
        "uq_documents_active_version",
        "documents",
        ["trip_id", "trip_version"],
        unique=True,
        postgresql_where=sa.text("status IN ('queued','generating')"),
    )
    op.create_index("ix_documents_trip", "documents", ["trip_id"])


def downgrade() -> None:
    op.drop_table("documents")
    op.drop_table("jobs")
