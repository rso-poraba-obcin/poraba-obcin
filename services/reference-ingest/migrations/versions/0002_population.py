"""population of the municipalities (SURS)

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-24
"""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "population",
        sa.Column("sifra", sa.String(3), nullable=False),
        sa.Column("counted_on", sa.Date, nullable=False),
        sa.Column("residents", sa.Integer, nullable=False),
        sa.Column("area_km2", sa.Float, nullable=False),
        sa.Column("loaded_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("sifra", "counted_on", name="pk_population"),
    )


def downgrade() -> None:
    op.drop_table("population")
