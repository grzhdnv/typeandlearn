"""Preserve alignment evidence and independent optional-work outcomes."""
from alembic import op
import sqlalchemy as sa

revision = "0011_alignment_readiness"
down_revision = "0010_nmt_characters"
branch_labels = None
depends_on = None


def upgrade():
    connection = op.get_bind()
    for table, name in [("texts", "optional_work"), ("sentences", "alignment_metadata"),
                        ("practice_sentences", "alignment_metadata")]:
        columns = {c["name"] for c in sa.inspect(connection).get_columns(table)}
        if name not in columns:
            op.add_column(table, sa.Column(name, sa.JSON(), nullable=True))


def downgrade():
    # Retain source-derived evidence across compatibility downgrades.
    pass
