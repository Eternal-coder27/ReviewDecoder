"""Enforce idempotent review identity per tenant and source.

Revision ID: 0002_review_identity_index
Revises: 0001_initial_schema
"""

from alembic import op

revision = "0002_review_identity_index"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "uq_reviews_tenant_source_external", "reviews",
        ["tenant_id", "source", "external_review_id"], unique=True,
    )


def downgrade() -> None:
    op.drop_index("uq_reviews_tenant_source_external", table_name="reviews")
