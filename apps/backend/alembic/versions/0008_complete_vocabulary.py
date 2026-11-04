"""Retain grammatical forms and account-language learned-word state."""

from alembic import op
import sqlalchemy as sa

revision = "0008_complete_vocabulary"
down_revision = "0007_llm_request_logs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    columns = {column["name"] for column in inspector.get_columns("word_frequencies")}
    if "forms" not in columns:
        op.add_column("word_frequencies", sa.Column("forms", sa.JSON(), nullable=True))
    if "learned_words" not in inspector.get_table_names():
        op.create_table("learned_words",
            sa.Column("owner_id", sa.String(), primary_key=True),
            sa.Column("language", sa.String(), primary_key=True),
            sa.Column("word", sa.String(), primary_key=True),
            sa.Column("learned_at", sa.Float(), nullable=False),
        )


def downgrade() -> None:
    # Compatibility rollback preserves source forms and learned choices. Older
    # application versions ignore the additive column/table; upgrade adopts them.
    pass
