"""Create the normalized schema and tenant row-level security.

Revision ID: 0001_initial_schema
Revises:
"""

import sqlalchemy as sa
from pgvector.sqlalchemy import Vector

from alembic import op

revision = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None


def _id() -> sa.Column[int]:
    return sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True)


def _tenant() -> sa.Column[int]:
    return sa.Column("tenant_id", sa.BigInteger(), sa.ForeignKey("tenants.id"), nullable=False)


def _created() -> sa.Column[object]:
    return sa.Column(
        "created_at", sa.DateTime(timezone=True),
        server_default=sa.func.now(), nullable=False,
    )


TENANT_TABLES = (
    "memberships", "credentials", "reviews", "embeddings", "themes",
    "review_themes", "ingest_jobs", "validation_runs", "drift_alerts",
    "llm_usage", "api_keys", "audit_log",
)


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.create_table("tenants", _id(), sa.Column("name", sa.String(255), nullable=False), _created())
    op.create_table(
        "users", _id(), sa.Column("external_subject", sa.String(255), nullable=False),
        sa.Column("email", sa.String(320)), _created(),
        sa.UniqueConstraint("external_subject"),
    )
    op.create_table(
        "memberships", _id(), _tenant(),
        sa.Column("user_id", sa.BigInteger(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("role", sa.String(16), nullable=False), _created(),
        sa.UniqueConstraint("tenant_id", "user_id", name="uq_membership_tenant_user"),
        sa.CheckConstraint("role IN ('admin', 'analyst', 'viewer')", name="ck_membership_role"),
    )
    op.create_table(
        "credentials", _id(), _tenant(),
        sa.Column("store", sa.String(32), nullable=False),
        sa.Column("encrypted_blob", sa.LargeBinary(), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False), _created(),
        sa.UniqueConstraint("tenant_id", "store", name="uq_credential_tenant_store"),
        sa.CheckConstraint("status IN ('active', 'needs_reconnect')", name="ck_credential_status"),
    )
    op.create_table(
        "reviews", _id(), _tenant(),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("external_review_id", sa.String(255), nullable=False),
        sa.Column("rating", sa.Integer()), sa.Column("raw_text", sa.Text()),
        sa.Column("redacted_text", sa.Text()), sa.Column("language", sa.String(32)),
        sa.Column("review_date", sa.DateTime(timezone=True)),
        sa.Column("app_version", sa.String(100)),
        sa.Column("sentiment_label", sa.String(16)),
        sa.Column("sentiment_score", sa.Numeric(5, 4)),
        sa.Column("is_uncertain", sa.Boolean()),
        sa.Column("model_version", sa.String(255)), _created(),
        sa.UniqueConstraint("tenant_id", "id", name="uq_review_tenant_id"),
        sa.CheckConstraint("rating BETWEEN 1 AND 5", name="ck_review_rating"),
    )
    op.create_table(
        "themes", _id(), _tenant(),
        sa.Column("label", sa.String(255), nullable=False),
        sa.Column("summary", sa.Text()),
        sa.Column("model_version", sa.String(255), nullable=False),
        sa.Column("window_start", sa.DateTime(timezone=True)),
        sa.Column("window_end", sa.DateTime(timezone=True)), _created(),
        sa.UniqueConstraint("tenant_id", "id", name="uq_theme_tenant_id"),
    )
    op.create_table(
        "embeddings", _id(), _tenant(),
        sa.Column("review_id", sa.BigInteger(), nullable=False),
        sa.Column("vector", Vector(), nullable=False),
        sa.Column("model_version", sa.String(255), nullable=False), _created(),
        sa.ForeignKeyConstraint(["tenant_id", "review_id"],
                                ["reviews.tenant_id", "reviews.id"],
                                name="fk_embedding_tenant_review"),
        sa.UniqueConstraint("tenant_id", "review_id", "model_version", name="uq_embedding_model"),
    )
    op.create_table(
        "review_themes", _id(), _tenant(),
        sa.Column("review_id", sa.BigInteger(), nullable=False),
        sa.Column("theme_id", sa.BigInteger(), nullable=False),
        sa.Column("relevance_score", sa.Numeric(5, 4)), _created(),
        sa.ForeignKeyConstraint(["tenant_id", "review_id"],
                                ["reviews.tenant_id", "reviews.id"],
                                name="fk_review_theme_tenant_review"),
        sa.ForeignKeyConstraint(["tenant_id", "theme_id"],
                                ["themes.tenant_id", "themes.id"],
                                name="fk_review_theme_tenant_theme"),
        sa.UniqueConstraint("tenant_id", "review_id", "theme_id", name="uq_review_theme_link"),
    )
    op.create_table(
        "ingest_jobs", _id(), _tenant(),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("received_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("inserted_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("duplicate_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("rejected_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("errors", sa.JSON()), _created(),
    )
    op.create_table(
        "validation_runs", _id(),
        sa.Column("tenant_id", sa.BigInteger(), sa.ForeignKey("tenants.id")),
        sa.Column("model_version", sa.String(255), nullable=False),
        sa.Column("accuracy", sa.Numeric(5, 4), nullable=False),
        sa.Column("macro_f1", sa.Numeric(5, 4), nullable=False),
        sa.Column("per_class_metrics", sa.JSON(), nullable=False),
        sa.Column("confusion_matrix", sa.JSON(), nullable=False), _created(),
    )
    op.create_table(
        "drift_alerts", _id(), _tenant(),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("window_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("metric", sa.String(100), nullable=False),
        sa.Column("value", sa.Numeric(12, 6), nullable=False),
        sa.Column("threshold", sa.Numeric(12, 6), nullable=False),
        sa.Column("state", sa.String(16), nullable=False), _created(),
        sa.CheckConstraint("state IN ('open', 'acknowledged', 'resolved')", name="ck_drift_state"),
    )
    op.create_table(
        "llm_usage", _id(), _tenant(),
        sa.Column("provider", sa.String(100), nullable=False),
        sa.Column("model", sa.String(255), nullable=False),
        sa.Column("tokens_in", sa.Integer(), nullable=False),
        sa.Column("tokens_out", sa.Integer(), nullable=False),
        sa.Column("cost", sa.Numeric(12, 6), nullable=False),
        sa.Column("purpose", sa.String(100), nullable=False), _created(),
    )
    op.create_table(
        "api_keys", _id(), _tenant(),
        sa.Column("hashed_key", sa.String(255), nullable=False),
        sa.Column("scopes", sa.JSON(), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True)), _created(),
        sa.UniqueConstraint("hashed_key"),
    )
    op.create_table(
        "audit_log", _id(), _tenant(),
        sa.Column("actor_id", sa.BigInteger(), sa.ForeignKey("users.id")),
        sa.Column("action", sa.String(100), nullable=False),
        sa.Column("target", sa.String(255), nullable=False), _created(),
    )
    for table in ("tenants", *TENANT_TABLES):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        selector = "id" if table == "tenants" else "tenant_id"
        op.execute(
            f"CREATE POLICY tenant_isolation ON {table} "
            f"USING ({selector} = nullif(current_setting('app.tenant_id', true), '')::bigint) "
            f"WITH CHECK ({selector} = nullif(current_setting('app.tenant_id', true), '')::bigint)"
        )


def downgrade() -> None:
    for table in reversed(TENANT_TABLES):
        op.drop_table(table)
    op.drop_table("users")
    op.drop_table("tenants")
    op.execute("DROP EXTENSION IF EXISTS vector")
