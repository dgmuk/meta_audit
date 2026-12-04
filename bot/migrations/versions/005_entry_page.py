"""Separate invitation views and CTA clicks from existing direct redirects."""
from alembic import op
import sqlalchemy as sa
revision='005'
down_revision='004'
branch_labels=None
depends_on=None
def upgrade():op.add_column('entry_clicks',sa.Column('stage',sa.String(16),nullable=False,server_default='direct'))
def downgrade():op.drop_column('entry_clicks','stage')
