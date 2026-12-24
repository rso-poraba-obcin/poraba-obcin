"""payments to builders per month; the service fills them in after the start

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
    op.add_column("month_summary", sa.Column("construction", sa.Numeric(16, 2)))
    op.add_column("month_summary", sa.Column("construction_rule", sa.String(16)))


def downgrade() -> None:
    op.drop_column("month_summary", "construction_rule")
    op.drop_column("month_summary", "construction")
