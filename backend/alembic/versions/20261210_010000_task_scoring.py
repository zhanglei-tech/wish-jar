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


def downgrade() -> None:
    # The CI migration check downgrades an empty database. Refuse to discard
    # live task/submission data; production rollback must restore a backup.
    bind = op.get_bind()
    if bind.scalar(sa.text("SELECT 1 FROM tasks LIMIT 1")) is not None:
        raise NotImplementedError("回滚会丢失任务计分配置，请恢复升级前的数据库备份")
    if bind.scalar(sa.text("SELECT 1 FROM submissions LIMIT 1")) is not None:
        raise NotImplementedError("回滚会丢失打卡档位，请恢复升级前的数据库备份")

    with op.batch_alter_table("submissions", schema=None) as batch_op:
        batch_op.drop_column("completed_at")
        batch_op.drop_column("scoring_tier")
    with op.batch_alter_table("tasks", schema=None) as batch_op:
        batch_op.drop_column("streak_started_at")
        batch_op.drop_column("scoring")
