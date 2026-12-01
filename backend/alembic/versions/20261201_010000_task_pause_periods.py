"""Store ordinary daily task pause periods.

Revision ID: 20261201_010000
Revises: 20261124_010000
"""

from alembic import op
import sqlalchemy as sa

revision = "20261201_010000"
down_revision = "20261124_010000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "tasks",
        sa.Column("pause_periods", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
    )


def downgrade() -> None:
    op.drop_column("tasks", "pause_periods")
