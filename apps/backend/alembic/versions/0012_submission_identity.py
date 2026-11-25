"""Make intake retries idempotent within an owner account."""
from alembic import op
import sqlalchemy as sa

revision = "0012_submission_identity"
down_revision = "0011_alignment_readiness"
branch_labels = None
depends_on = None


def upgrade():
    columns = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("texts")}
    for name in ("submission_id", "submission_hash"):
        if name not in columns:
            op.add_column("texts", sa.Column(name, sa.String(), nullable=True))
    indexes = {i["name"] for i in sa.inspect(op.get_bind()).get_indexes("texts")}
    if "ix_texts_owner_submission" not in indexes:
        op.create_index("ix_texts_owner_submission", "texts", ["owner_id", "submission_id"], unique=True)


def downgrade():
    # Retain retry identities to avoid duplicate imports after compatibility rollback.
    pass
