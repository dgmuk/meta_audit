"""Button attribution, stop context, anonymous bot-entry clicks."""
from alembic import op
import sqlalchemy as sa
revision='002'
down_revision='001'
branch_labels=None
depends_on=None

def upgrade():
    op.add_column('events',sa.Column('details',sa.JSON(),nullable=True))
    op.add_column('links',sa.Column('message_key',sa.String(16),nullable=True))
    op.create_table('entry_clicks',sa.Column('id',sa.String(36),primary_key=True),
        sa.Column('session_hash',sa.String(64),nullable=False),sa.Column('source',sa.String(64),nullable=False),
        sa.Column('created_at',sa.DateTime(),nullable=False))
    op.create_index('ix_entry_clicks_session_hash','entry_clicks',['session_hash'])
    op.create_index('ix_entry_clicks_created_at','entry_clicks',['created_at'])

def downgrade():
    op.drop_table('entry_clicks')
    op.drop_column('links','message_key')
    op.drop_column('events','details')
