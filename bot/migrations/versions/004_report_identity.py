"""A forwarded attribution link is not permission to read another report."""
from alembic import op
import sqlalchemy as sa
revision='004'
down_revision='003'
branch_labels=None
depends_on=None
def upgrade():
    for table in ('web_sessions','audit_reports'):op.add_column(table,sa.Column('verified_user_id',sa.BigInteger(),nullable=True))
    op.create_index('ix_audit_reports_verified_user_id','audit_reports',['verified_user_id'])
def downgrade():
    op.drop_index('ix_audit_reports_verified_user_id',table_name='audit_reports')
    for table in ('web_sessions','audit_reports'):op.drop_column(table,'verified_user_id')
