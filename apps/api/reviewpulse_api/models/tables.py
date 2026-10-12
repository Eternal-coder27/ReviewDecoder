"""Normalized tenant-scoped persistence schema."""

from datetime import datetime
from decimal import Decimal
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class IdMixin:
    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)


class CreatedAtMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class Tenant(Base, IdMixin, CreatedAtMixin):
    __tablename__ = "tenants"
    name: Mapped[str] = mapped_column(String(255), nullable=False)


class User(Base, IdMixin, CreatedAtMixin):
    __tablename__ = "users"
    external_subject: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    email: Mapped[str | None] = mapped_column(String(320))


class Membership(Base, IdMixin, CreatedAtMixin):
    __tablename__ = "memberships"
    __table_args__ = (
        UniqueConstraint("tenant_id", "user_id", name="uq_membership_tenant_user"),
        CheckConstraint("role IN ('admin', 'analyst', 'viewer')", name="ck_membership_role"),
    )
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)


class Credential(Base, IdMixin, CreatedAtMixin):
    __tablename__ = "credentials"
    __table_args__ = (
        UniqueConstraint("tenant_id", "store", name="uq_credential_tenant_store"),
        CheckConstraint("status IN ('active', 'needs_reconnect')", name="ck_credential_status"),
    )
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    store: Mapped[str] = mapped_column(String(32), nullable=False)
    encrypted_blob: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class Review(Base, IdMixin, CreatedAtMixin):
    __tablename__ = "reviews"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_review_tenant_id"),
        CheckConstraint("rating BETWEEN 1 AND 5", name="ck_review_rating"),
    )
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    external_review_id: Mapped[str] = mapped_column(String(255), nullable=False)
    rating: Mapped[int | None] = mapped_column(Integer)
    raw_text: Mapped[str | None] = mapped_column(Text)
    redacted_text: Mapped[str | None] = mapped_column(Text)
    language: Mapped[str | None] = mapped_column(String(32))
    review_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    app_version: Mapped[str | None] = mapped_column(String(100))
    sentiment_label: Mapped[str | None] = mapped_column(String(16))
    sentiment_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
    is_uncertain: Mapped[bool | None] = mapped_column(Boolean)
    model_version: Mapped[str | None] = mapped_column(String(255))


class Embedding(Base, IdMixin, CreatedAtMixin):
    __tablename__ = "embeddings"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id", "review_id"],
                             ["reviews.tenant_id", "reviews.id"],
                             name="fk_embedding_tenant_review"),
        UniqueConstraint("tenant_id", "review_id", "model_version", name="uq_embedding_model"),
    )
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    review_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    vector: Mapped[list[float]] = mapped_column(Vector(), nullable=False)
    model_version: Mapped[str] = mapped_column(String(255), nullable=False)


class Theme(Base, IdMixin, CreatedAtMixin):
    __tablename__ = "themes"
    __table_args__ = (UniqueConstraint("tenant_id", "id", name="uq_theme_tenant_id"),)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    label: Mapped[str] = mapped_column(String(255), nullable=False)
    summary: Mapped[str | None] = mapped_column(Text)
    model_version: Mapped[str] = mapped_column(String(255), nullable=False)
    window_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    window_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ReviewTheme(Base, IdMixin, CreatedAtMixin):
    __tablename__ = "review_themes"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id", "review_id"],
                             ["reviews.tenant_id", "reviews.id"],
                             name="fk_review_theme_tenant_review"),
        ForeignKeyConstraint(["tenant_id", "theme_id"],
                             ["themes.tenant_id", "themes.id"],
                             name="fk_review_theme_tenant_theme"),
        UniqueConstraint("tenant_id", "review_id", "theme_id", name="uq_review_theme_link"),
    )
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    review_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    theme_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    relevance_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))


class IngestJob(Base, IdMixin, CreatedAtMixin):
    __tablename__ = "ingest_jobs"
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    received_count: Mapped[int] = mapped_column(Integer, server_default="0", nullable=False)
    inserted_count: Mapped[int] = mapped_column(Integer, server_default="0", nullable=False)
    duplicate_count: Mapped[int] = mapped_column(Integer, server_default="0", nullable=False)
    rejected_count: Mapped[int] = mapped_column(Integer, server_default="0", nullable=False)
    errors: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON)


class ValidationRun(Base, IdMixin, CreatedAtMixin):
    __tablename__ = "validation_runs"
    tenant_id: Mapped[int | None] = mapped_column(ForeignKey("tenants.id"))
    model_version: Mapped[str] = mapped_column(String(255), nullable=False)
    accuracy: Mapped[Decimal] = mapped_column(Numeric(5, 4), nullable=False)
    macro_f1: Mapped[Decimal] = mapped_column(Numeric(5, 4), nullable=False)
    per_class_metrics: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    confusion_matrix: Mapped[list[list[int]]] = mapped_column(JSON, nullable=False)


class DriftAlert(Base, IdMixin, CreatedAtMixin):
    __tablename__ = "drift_alerts"
    __table_args__ = (
        CheckConstraint("state IN ('open', 'acknowledged', 'resolved')", name="ck_drift_state"),
    )
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    window_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    metric: Mapped[str] = mapped_column(String(100), nullable=False)
    value: Mapped[Decimal] = mapped_column(Numeric(12, 6), nullable=False)
    threshold: Mapped[Decimal] = mapped_column(Numeric(12, 6), nullable=False)
    state: Mapped[str] = mapped_column(String(16), nullable=False)


class LlmUsage(Base, IdMixin, CreatedAtMixin):
    __tablename__ = "llm_usage"
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    provider: Mapped[str] = mapped_column(String(100), nullable=False)
    model: Mapped[str] = mapped_column(String(255), nullable=False)
    tokens_in: Mapped[int] = mapped_column(Integer, nullable=False)
    tokens_out: Mapped[int] = mapped_column(Integer, nullable=False)
    cost: Mapped[Decimal] = mapped_column(Numeric(12, 6), nullable=False)
    purpose: Mapped[str] = mapped_column(String(100), nullable=False)


class ApiKey(Base, IdMixin, CreatedAtMixin):
    __tablename__ = "api_keys"
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    hashed_key: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    scopes: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AuditLog(Base, IdMixin, CreatedAtMixin):
    __tablename__ = "audit_log"
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(String(100), nullable=False)
    target: Mapped[str] = mapped_column(String(255), nullable=False)


Index("uq_reviews_tenant_source_external", Review.tenant_id, Review.source,
      Review.external_review_id, unique=True)
