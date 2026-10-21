"""Store owner-private provider request/response history."""
from alembic import op
import sqlalchemy as sa

revision = "0007_llm_request_logs"
down_revision = "0006_durable_intake"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if "llm_request_logs" in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table("llm_request_logs",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("owner_id", sa.String(), nullable=False),
        sa.Column("text_id", sa.Integer(), sa.ForeignKey("texts.id", ondelete="CASCADE")), sa.Column("text_title", sa.String()),
        sa.Column("run_id", sa.String()), sa.Column("provider_call_id", sa.String()),
        sa.Column("provider", sa.String(), nullable=False), sa.Column("model", sa.String(), nullable=False),
        sa.Column("response_model", sa.String()), sa.Column("task", sa.String(), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False), sa.Column("duration_ms", sa.Integer()),
        sa.Column("status", sa.String(), nullable=False), sa.Column("status_code", sa.Integer()),
        sa.Column("request_body", sa.Text(), nullable=False), sa.Column("response_body", sa.Text()),
        sa.Column("error_type", sa.String()), sa.Column("prompt_tokens", sa.Integer()),
        sa.Column("completion_tokens", sa.Integer()), sa.Column("total_tokens", sa.Integer()),
        sa.Column("cached_tokens", sa.Integer()), sa.Column("estimated_cost_usd", sa.Float()),
    )
    for column in ("owner_id", "text_id", "created_at"):
        op.create_index(f"ix_llm_request_logs_{column}", "llm_request_logs", [column])


def downgrade() -> None:
    # Additive compatibility rollback: retain private history, as with saved
    # sources in 0006. The previous app ignores this table. Re-upgrade adopts it.
    pass
