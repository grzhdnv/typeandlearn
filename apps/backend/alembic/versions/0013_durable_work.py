"""Stable work identities, deferred retries and provider/work association."""
from alembic import op
import sqlalchemy as sa
from uuid import uuid4
revision = "0013_durable_work"
down_revision = "0012_submission_identity"
branch_labels = None
depends_on = None


def upgrade():
    connection = op.get_bind()
    for table, fields in [("background_jobs", [("work_identity", sa.String()), ("work_key", sa.String()), ("error_code", sa.String()), ("retry_at", sa.DateTime(timezone=True))]),
                          ("provider_calls", [("background_job_id", sa.Integer()), ("background_work_key", sa.String())])]:
        columns = {c["name"] for c in sa.inspect(connection).get_columns(table)}
        for name, kind in fields:
            if name not in columns:
                op.add_column(table, sa.Column(name, kind, nullable=True))
    rows = connection.execute(sa.text("SELECT id FROM background_jobs WHERE work_identity IS NULL")).all()
    for row in rows:
        connection.execute(sa.text("UPDATE background_jobs SET work_identity=:key WHERE id=:id"), {"key": uuid4().hex, "id": row[0]})
    indexes = {i["name"] for i in sa.inspect(connection).get_indexes("background_jobs")}
    if "ix_work_identity" not in indexes:
        op.create_index("ix_work_identity", "background_jobs", ["owner_id", "text_id", "work_key"], unique=True)
    for table, column in [("background_jobs", "retry_at"), ("provider_calls", "background_job_id"), ("provider_calls", "background_work_key")]:
        name = f"ix_{table}_{column}"
        if name not in {i["name"] for i in sa.inspect(connection).get_indexes(table)}:
            op.create_index(name, table, [column])


def downgrade():
    # Preserve resumable work and replay authorization through compatibility rollback.
    pass
