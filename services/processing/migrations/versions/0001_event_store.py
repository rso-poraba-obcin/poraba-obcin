"""event store (write model) and month_status projection (read model)

Revision ID: 0001
Revises:
Create Date: 2026-11-02
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Append-only. Rows are never updated or deleted; state is derived by replaying them.
    op.create_table(
        "events",
        sa.Column("seq", sa.BigInteger, primary_key=True),
        sa.Column("event_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("stream_id", sa.Text, nullable=False),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("event_type", sa.Text, nullable=False),
        sa.Column("schema_version", sa.Integer, nullable=False),
        sa.Column("payload", pg.JSONB, nullable=False),
        sa.Column("metadata", pg.JSONB, nullable=False),
        sa.Column("causation_id", pg.UUID(as_uuid=True)),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "recorded_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.PrimaryKeyConstraint("seq", name="pk_events"),
        sa.UniqueConstraint("event_id", name="uq_events_event_id"),
        # Optimistic concurrency: two writers cannot both append version N to a stream.
        sa.UniqueConstraint("stream_id", "version", name="uq_events_stream_id"),
        # Idempotency: an incoming event causes a given event type at most once.
        sa.UniqueConstraint("causation_id", "event_type", name="uq_events_causation_id"),
    )
    op.create_index("ix_events_event_type", "events", ["event_type"])

    op.create_table(
        "month_status",
        sa.Column("obcina", sa.String(3), nullable=False),
        sa.Column("period", sa.String(7), nullable=False),
        sa.Column("stream_version", sa.Integer, nullable=False),
        sa.Column("files_received", sa.Integer, nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("blob_path", sa.Text, nullable=False),
        sa.Column("row_count", sa.Integer, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("obcina", "period", name="pk_month_status"),
    )


def downgrade() -> None:
    op.drop_table("month_status")
    op.drop_table("events")
