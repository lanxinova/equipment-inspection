"""保留既有路线及任务，化学触发状态仅由新规则写入。"""
from alembic import op
import sqlalchemy as sa

revision = '0006_chemistry_triggers'
down_revision = '0005_clause_snapshots'
branch_labels = None
depends_on = None


def upgrade():
    inspector = sa.inspect(op.get_bind())
    for table, names in [('inspection_routes', ('chemistry_rule', 'chemistry_state')),
                         ('inspection_tasks', ('trigger_snapshot',))]:
        existing = {c['name'] for c in inspector.get_columns(table)}
        for name in names:
            if name not in existing:
                op.add_column(table, sa.Column(name, sa.JSON(), nullable=True))


def downgrade():
    raise RuntimeError('Destructive downgrade is disabled; restore a verified backup separately')
