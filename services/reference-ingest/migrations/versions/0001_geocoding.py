"""address register, recipients with their location, Geoapify usage per day

Revision ID: 0001
Revises:
Create Date: 2026-12-24
"""

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "register",
        sa.Column("street", sa.Text, nullable=False),
        sa.Column("number", sa.Integer, nullable=False),
        sa.Column("postcode", sa.String(4), nullable=False),
        sa.Column("suffix", sa.String(2), nullable=False),
        sa.Column("post", sa.Text, nullable=False),
        sa.Column("latitude", sa.Float, nullable=False),
        sa.Column("longitude", sa.Float, nullable=False),
        sa.Column("is_ambiguous", sa.Boolean, nullable=False),
        sa.PrimaryKeyConstraint("street", "number", "postcode", "suffix", name="pk_register"),
    )
    op.create_table(
        "register_loads",
        sa.Column("id", sa.BigInteger, sa.Identity(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("blob_path", sa.Text, nullable=False),
        sa.Column("source_date", sa.Date, nullable=False),
        sa.Column("row_count", sa.Integer, nullable=False),
        sa.Column("loaded_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_register_loads"),
    )
    op.create_table(
        "recipients",
        sa.Column("id", sa.BigInteger, sa.Identity(), nullable=False),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("address", sa.Text, nullable=False),
        sa.Column("name_key", sa.Text, nullable=False),
        sa.Column("street", sa.Text),
        sa.Column("number", sa.Integer),
        sa.Column("suffix", sa.String(2)),
        sa.Column("postcode", sa.String(4)),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("needs_match", sa.Boolean, nullable=False),
        sa.Column("latitude", sa.Float),
        sa.Column("longitude", sa.Float),
        sa.Column("source", sa.String(16)),
        sa.Column("is_approximate", sa.Boolean, nullable=False),
        sa.Column("asked_at", sa.DateTime(timezone=True)),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.PrimaryKeyConstraint("id", name="pk_recipients"),
    )
    op.create_index("uq_recipients_name_address", "recipients", ["name", "address"], unique=True)
    op.create_index("ix_recipients_name_key", "recipients", ["name_key"])
    op.create_index("ix_recipients_status_id", "recipients", ["status", "id"])
    op.create_index(
        "ix_recipients_unmatched", "recipients", ["id"], postgresql_where=sa.text("needs_match")
    )
    op.create_table(
        "geoapify_usage",
        sa.Column("day", sa.Date, nullable=False),
        sa.Column("requests", sa.Integer, nullable=False),
        sa.PrimaryKeyConstraint("day", name="pk_geoapify_usage"),
    )


def downgrade() -> None:
    op.drop_table("geoapify_usage")
    op.drop_table("recipients")
    op.drop_table("register_loads")
    op.drop_table("register")
