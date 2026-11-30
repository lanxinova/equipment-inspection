"""为新模板和任务添加引用，保留历史任务原状。"""
from alembic import op
import sqlalchemy as sa

revision = '0005_clause_snapshots'
down_revision = '0004_reliability_state'
branch_labels = None
depends_on = None


def upgrade():
    inspector = sa.inspect(op.get_bind())
    for table, column, kind in (
        ('inspection_points', 'citation', sa.JSON()),
        ('inspection_points', 'retired_at', sa.DateTime()),
        ('inspection_tasks', 'point_snapshot', sa.JSON()),
    ):
        if column not in {c['name'] for c in inspector.get_columns(table)}:
            op.add_column(table, sa.Column(column, kind, nullable=True))


def downgrade():
    raise RuntimeError('Destructive downgrade is disabled; restore a verified backup separately')
