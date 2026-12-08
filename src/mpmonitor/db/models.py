"""Modelos SQLAlchemy. Solo infraestructura de persistencia."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from mpmonitor.db.base import Base, utc_now
from mpmonitor.db.types import UTCDateTime


class OpportunityORM(Base):
    __tablename__ = "opportunities"
    __table_args__ = (
        UniqueConstraint(
            "source",
            "external_id",
            name="uq_opportunities_source_external_id",
        ),
        Index("ix_opportunities_source_status", "source", "status"),
        Index("ix_opportunities_closes_at", "closes_at"),
        Index("ix_opportunities_first_seen_at", "first_seen_at"),
        Index("ix_opportunities_region", "buyer_region_code"),
        Index("ix_opportunities_relevance_score", "relevance_score"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    external_id: Mapped[str] = mapped_column(String(200), nullable=False)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    buyer_code: Mapped[str | None] = mapped_column(String(100), nullable=True)
    buyer_name: Mapped[str] = mapped_column(String(500), nullable=False)
    buyer_rut: Mapped[str | None] = mapped_column(String(100), nullable=True)
    buyer_region_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    buyer_region_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    buyer_commune: Mapped[str | None] = mapped_column(String(200), nullable=True)
    modality: Mapped[str] = mapped_column(String(100), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    source_status: Mapped[str] = mapped_column(String(100), nullable=False)
    published_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    closes_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    budget_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    budget_currency: Mapped[str] = mapped_column(String(3), nullable=False, default="CLP")
    budget_is_published: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    budget_kind: Mapped[str | None] = mapped_column(String(50), nullable=True)
    official_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    work_mode: Mapped[str] = mapped_column(String(16), nullable=False, default="desconocido")
    relevance_score: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    first_seen_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    last_checked_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    last_changed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    raw_data: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
    )

    categories: Mapped[list[OpportunityCategoryORM]] = relationship(
        back_populates="opportunity",
        cascade="all, delete-orphan",
        lazy="selectin",
    )
    evaluations: Mapped[list[EvaluationORM]] = relationship(
        back_populates="opportunity",
        cascade="all, delete-orphan",
        lazy="selectin",
    )


class OpportunityCategoryORM(Base):
    __tablename__ = "opportunity_categories"
    __table_args__ = (
        UniqueConstraint(
            "opportunity_id",
            "category",
            name="uq_opportunity_categories_opportunity_category",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    opportunity_id: Mapped[int] = mapped_column(
        ForeignKey("opportunities.id", ondelete="CASCADE"),
        nullable=False,
    )
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    matched_terms: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    score: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    opportunity: Mapped[OpportunityORM] = relationship(back_populates="categories")


class EvaluationORM(Base):
    __tablename__ = "evaluations"
    __table_args__ = (
        Index(
            "uq_evaluations_current",
            "opportunity_id",
            unique=True,
            sqlite_where=text("is_current = 1"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    opportunity_id: Mapped[int] = mapped_column(
        ForeignKey("opportunities.id", ondelete="CASCADE"),
        nullable=False,
    )
    viability: Mapped[str] = mapped_column(String(16), nullable=False)
    score: Mapped[int] = mapped_column(Integer, nullable=False)
    reasons: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    data_gaps: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    confidence: Mapped[str] = mapped_column(String(16), nullable=False)
    rules_version: Mapped[str] = mapped_column(String(50), nullable=False)
    evaluated_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    is_current: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    opportunity: Mapped[OpportunityORM] = relationship(back_populates="evaluations")


class NotificationORM(Base):
    __tablename__ = "notifications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    opportunity_id: Mapped[int | None] = mapped_column(
        ForeignKey("opportunities.id", ondelete="SET NULL"),
        nullable=True,
    )
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    dedupe_key: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    sent_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    telegram_message_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utc_now)


class CollectionRunORM(Base):
    __tablename__ = "collection_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    started_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="running")
    items_fetched: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    items_new: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    items_updated: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    requests_used: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)


class ApiUsageORM(Base):
    __tablename__ = "api_usage"

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    source: Mapped[str] = mapped_column(String(32), primary_key=True)
    request_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
