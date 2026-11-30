"""保留既有设备记录，周期维护与检定校准计划及去重状态按需写入。"""
from alembic import op
import sqlalchemy as sa

revision = '0007_calibration_reminders'
down_revision = '0006_chemistry_triggers'
branch_labels = None
depends_on = None


def upgrade():
    inspector = sa.inspect(op.get_bind())
    existing = {c['name'] for c in inspector.get_columns('equipments')}
    for name in ('calibration_plan', 'calibration_state'):
        if name not in existing:
            op.add_column('equipments', sa.Column(name, sa.JSON(), nullable=True))


def downgrade():
    raise RuntimeError('Destructive downgrade is disabled; restore a verified backup separately')
