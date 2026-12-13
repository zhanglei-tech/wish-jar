"""Configure when ordinary weekly tasks open each week.

Revision ID: 20261213_020000
Revises: 20261213_010000
"""

from alembic import op
import sqlalchemy as sa

revision = "20261213_020000"
down_revision = "20261213_010000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tasks", sa.Column("weekly_start_day", sa.Integer(), nullable=False, server_default="1"))
    op.add_column("tasks", sa.Column("weekly_start_time", sa.String(5), nullable=False, server_default="00:00"))


def downgrade() -> None:
    op.drop_column("tasks", "weekly_start_time")
    op.drop_column("tasks", "weekly_start_day")
