"""Separate character accounting from LLM tokens without rewriting old calls."""
from alembic import op
import sqlalchemy as sa

revision = "0010_nmt_characters"
down_revision = "0009_shared_dictionary"
branch_labels = None
depends_on = None


def upgrade():
    connection = op.get_bind()
    columns = {c["name"] for c in sa.inspect(connection).get_columns("provider_calls")}
    for column in [sa.Column("characters", sa.Integer(), nullable=False, server_default="0"),
                   sa.Column("metered_characters", sa.Integer(), nullable=True),
                   sa.Column("request_hash", sa.String(), nullable=True)]:
        if column.name not in columns:
            op.add_column("provider_calls", column)


def downgrade():
    # Older versions ignore the additive accounting fields; retain quota evidence.
    pass
