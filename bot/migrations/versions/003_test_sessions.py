"""Keep test reports/events distinct from the real conversion funnel."""
from alembic import op
import sqlalchemy as sa
revision='003'
down_revision='002'
branch_labels=None
depends_on=None
def upgrade():
    for table in ('web_sessions','audit_reports'):op.add_column(table,sa.Column('is_test',sa.Boolean(),nullable=False,server_default=sa.false()))
def downgrade():
    for table in ('web_sessions','audit_reports'):op.drop_column(table,'is_test')
