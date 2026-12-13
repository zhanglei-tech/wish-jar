"""Preserve task history when deleting ordinary and parent tasks.

Revision ID: 20261213_010000
Revises: 20261210_010000
"""

from alembic import op
import sqlalchemy as sa

revision = "20261213_010000"
down_revision = "20261210_010000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tasks", sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("parent_tasks", sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    # Keep deleted tasks inactive if the previous application version is restored.
    op.drop_column("parent_tasks", "deleted_at")
    op.drop_column("tasks", "deleted_at")
