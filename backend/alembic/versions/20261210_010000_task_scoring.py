"""Add task scoring rules and immutable submission tier snapshots.

Revision ID: 20261210_010000
Revises: 20261201_010000
"""

from alembic import op
import sqlalchemy as sa

revision = "20261210_010000"
down_revision = "20261201_010000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "tasks",
        sa.Column("scoring", sa.JSON(), nullable=False, server_default=sa.text("'{\"mode\":\"fixed\"}'")),
    )
    op.add_column("tasks", sa.Column("streak_started_at", sa.DateTime(timezone=True)))
    op.add_column("submissions", sa.Column("scoring_tier", sa.JSON(none_as_null=True)))
    op.add_column("submissions", sa.Column("completed_at", sa.DateTime(timezone=True)))
    # Older weekly tasks could store a percentage but never used it.
    op.execute("UPDATE tasks SET streak_bonus_percent = 0 WHERE task_type = 'weekly'")


def downgrade() -> None:
    raise NotImplementedError("恢复升级前的备份，避免丢失任务计分配置和打卡档位")
