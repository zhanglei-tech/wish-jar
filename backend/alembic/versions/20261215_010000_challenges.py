"""Add continuous challenges to child and parent tasks.

Revision ID: 20261215_010000
Revises: 20261213_030000
"""

import sqlalchemy as sa
from alembic import op

revision = '20261215_010000'
down_revision = '20261213_030000'
branch_labels = None
depends_on = None


columns = (
    ('tasks', 'challenge'),
    ('parent_tasks', 'challenge'),
    ('submissions', 'challenge_entry'),
    ('parent_task_submissions', 'challenge_entry'),
)


def upgrade() -> None:
    for table, column in columns:
        op.add_column(table, sa.Column(column, sa.JSON(none_as_null=True), nullable=True))


def downgrade() -> None:
    for table, column in columns:
        if op.get_bind().execute(sa.text(f'SELECT 1 FROM {table} WHERE {column} IS NOT NULL LIMIT 1')).first():
            raise NotImplementedError('Restore the pre-upgrade backup to roll back recorded challenges')
    for table, column in reversed(columns):
        with op.batch_alter_table(table) as batch:
            batch.drop_column(column)
