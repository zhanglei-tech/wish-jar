"""Confirm legacy parent task submissions when they were submitted.

Revision ID: 20261213_030000
Revises: 20261213_020000
"""

from alembic import op
import sqlalchemy as sa

revision = "20261213_030000"
down_revision = "20261213_020000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    submissions = sa.table(
        "parent_task_submissions",
        sa.column("confirmed_at", sa.DateTime(timezone=True)),
        sa.column("submitted_at", sa.DateTime(timezone=True)),
    )
    op.execute(
        submissions.update()
        .where(submissions.c.confirmed_at.is_(None))
        .values(confirmed_at=submissions.c.submitted_at)
    )


def downgrade() -> None:
    raise NotImplementedError(
        "Parent task auto-confirmation data migration cannot be reversed"
    )
