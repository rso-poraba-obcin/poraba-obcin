"""month_summary and month_recipient read models

Revision ID: 0001
Revises:
Create Date: 2026-12-02
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

MONEY = sa.Numeric(16, 2)


def upgrade() -> None:
    op.create_table(
        "month_summary",
        sa.Column("obcina", sa.String(3), nullable=False),
        sa.Column("period", sa.String(7), nullable=False),
        sa.Column("year", sa.Integer, nullable=False),
        sa.Column("payment_count", sa.Integer, nullable=False),
        sa.Column("gross", MONEY, nullable=False),
        sa.Column("spending", MONEY, nullable=False),
        sa.Column("salary", MONEY, nullable=False),
        sa.Column("tax", MONEY, nullable=False),
        sa.Column("own", MONEY, nullable=False),
        sa.Column("spending_count", sa.Integer, nullable=False),
        sa.Column("recipient_count", sa.Integer, nullable=False),
        sa.Column("source_sha256", sa.String(64), nullable=False),
        sa.Column("event_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("event_occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.PrimaryKeyConstraint("obcina", "period", name="pk_month_summary"),
    )
    op.create_index("ix_month_summary_year", "month_summary", ["year"])

    op.create_table(
        "month_recipient",
        sa.Column("obcina", sa.String(3), nullable=False),
        sa.Column("period", sa.String(7), nullable=False),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("address", sa.Text, nullable=False),
        sa.Column("year", sa.Integer, nullable=False),
        sa.Column("payment_count", sa.Integer, nullable=False),
        sa.Column("amount", MONEY, nullable=False),
        sa.PrimaryKeyConstraint("obcina", "period", "name", "address", name="pk_month_recipient"),
    )
    op.create_index("ix_month_recipient_obcina_year", "month_recipient", ["obcina", "year"])


def downgrade() -> None:
    op.drop_table("month_recipient")
    op.drop_table("month_summary")
