"""Repositorios de persistencia.

La conversión entre modelos de dominio y filas ORM es explícita. Las reglas de
negocio no conocen SQLAlchemy.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import case, delete, func, or_, select, update
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from mpmonitor.db.models import (
    ApiUsageORM,
    CollectionRunORM,
    EvaluationORM,
    OpportunityCategoryORM,
    OpportunityORM,
)
from mpmonitor.domain.enums import (
    Category,
    Confidence,
    OpportunityStatus,
    Source,
    Viability,
    WorkMode,
)
from mpmonitor.domain.models import (
    Budget,
    Buyer,
    DetectedCategory,
    Opportunity,
    ViabilityAssessment,
)


def _iso(value: datetime | None) -> str | None:
    return value.astimezone(UTC).isoformat() if value is not None else None


def _content_hash(opportunity: Opportunity) -> str:
    payload = {
        "title": opportunity.title,
        "description": opportunity.description,
        "buyer": opportunity.buyer.model_dump(mode="json"),
        "modality": opportunity.modality,
        "status": opportunity.status.value,
        "source_status": opportunity.source_status,
        "published_at": _iso(opportunity.published_at),
        "closes_at": _iso(opportunity.closes_at),
        "budget": opportunity.budget.model_dump(mode="json"),
        "official_url": str(opportunity.official_url) if opportunity.official_url else None,
    }
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _to_values(opportunity: Opportunity, now: datetime) -> dict[str, Any]:
    return {
        "source": opportunity.source.value,
        "external_id": opportunity.external_id,
        "title": opportunity.title,
        "description": opportunity.description,
        "buyer_code": opportunity.buyer.code,
        "buyer_name": opportunity.buyer.name,
        "buyer_rut": opportunity.buyer.rut,
        "buyer_region_code": opportunity.buyer.region_code,
        "buyer_region_name": opportunity.buyer.resolved_region_name,
        "buyer_commune": opportunity.buyer.commune,
        "modality": opportunity.modality,
        "status": opportunity.status.value,
        "source_status": opportunity.source_status,
        "published_at": opportunity.published_at,
        "closes_at": opportunity.closes_at,
        "budget_amount": opportunity.budget.amount,
        "budget_currency": opportunity.budget.currency,
        "budget_is_published": opportunity.budget.is_published,
        "budget_kind": opportunity.budget.kind,
        "official_url": str(opportunity.official_url) if opportunity.official_url else None,
        "work_mode": opportunity.work_mode.value,
        "relevance_score": opportunity.relevance_score,
        "is_active": opportunity.is_open_at(now),
        "first_seen_at": opportunity.first_seen_at,
        "last_checked_at": opportunity.last_checked_at,
        "last_changed_at": opportunity.last_changed_at,
        "raw_data": opportunity.raw_data,
        "created_at": now,
        "updated_at": now,
    }


def _to_domain(row: OpportunityORM) -> Opportunity:
    return Opportunity(
        source=Source(row.source),
        external_id=row.external_id,
        title=row.title,
        description=row.description,
        buyer=Buyer(
            code=row.buyer_code,
            name=row.buyer_name,
            rut=row.buyer_rut,
            region_code=row.buyer_region_code,
            region_name=row.buyer_region_name,
            commune=row.buyer_commune,
        ),
        modality=row.modality,
        status=OpportunityStatus(row.status),
        source_status=row.source_status,
        published_at=row.published_at,
        closes_at=row.closes_at,
        budget=Budget(
            amount=row.budget_amount,
            currency=row.budget_currency,
            is_published=row.budget_is_published,
            kind=row.budget_kind,
        ),
        official_url=row.official_url,
        work_mode=WorkMode(row.work_mode),
        relevance_score=row.relevance_score,
        first_seen_at=row.first_seen_at,
        last_checked_at=row.last_checked_at,
        last_changed_at=row.last_changed_at,
        raw_data=row.raw_data or {},
    )


class OpportunityRepository:
    """Persistencia idempotente de oportunidades."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def upsert(self, opportunity: Opportunity, *, now: datetime | None = None) -> Opportunity:
        """Inserta o actualiza por ``(source, external_id)``.

        ``first_seen_at`` se conserva en la base al actualizar. ``last_changed_at``
        solo cambia cuando cambia el contenido normalizado.
        """

        moment = now or datetime.now(UTC)
        if moment.tzinfo is None:
            raise ValueError("now debe incluir zona horaria")
        values = _to_values(opportunity, moment)
        content_hash = _content_hash(opportunity)
        values["content_hash"] = content_hash

        insert_stmt = sqlite_insert(OpportunityORM).values(**values)
        protected = {"source", "external_id", "first_seen_at", "created_at", "content_hash"}
        update_values: dict[str, Any] = {
            key: getattr(insert_stmt.excluded, key) for key in values if key not in protected
        }
        update_values["content_hash"] = content_hash
        update_values["updated_at"] = moment
        update_values["last_changed_at"] = case(
            (OpportunityORM.content_hash != content_hash, values["last_checked_at"]),
            else_=OpportunityORM.last_changed_at,
        )

        stmt = insert_stmt.on_conflict_do_update(
            index_elements=[OpportunityORM.source, OpportunityORM.external_id],
            set_=update_values,
        )
        self.session.execute(stmt)
        self.session.flush()

        row = self.get_orm(opportunity.source, opportunity.external_id)
        if row is None:
            raise RuntimeError("La oportunidad no se encontró después del upsert")
        return _to_domain(row)

    def get_orm(self, source: Source, external_id: str) -> OpportunityORM | None:
        stmt = select(OpportunityORM).where(
            OpportunityORM.source == source.value,
            OpportunityORM.external_id == external_id,
        )
        return self.session.scalar(stmt)

    def get(self, source: Source, external_id: str) -> Opportunity | None:
        row = self.get_orm(source, external_id)
        return _to_domain(row) if row is not None else None

    def get_db_id(self, source: Source, external_id: str) -> int | None:
        stmt = select(OpportunityORM.id).where(
            OpportunityORM.source == source.value,
            OpportunityORM.external_id == external_id,
        )
        return self.session.scalar(stmt)

    def list_active(
        self,
        *,
        moment: datetime | None = None,
        region_code: int | None = None,
        limit: int = 100,
    ) -> list[Opportunity]:
        if limit <= 0:
            raise ValueError("limit debe ser positivo")
        current = moment or datetime.now(UTC)
        stmt = select(OpportunityORM).where(
            OpportunityORM.is_active.is_(True),
            OpportunityORM.status == OpportunityStatus.PUBLISHED.value,
            or_(
                OpportunityORM.closes_at.is_(None),
                OpportunityORM.closes_at > current,
            ),
        )
        if region_code is not None:
            stmt = stmt.where(OpportunityORM.buyer_region_code == region_code)
        stmt = stmt.order_by(
            OpportunityORM.closes_at.asc().nulls_last(),
            OpportunityORM.first_seen_at.desc(),
        ).limit(limit)
        return [_to_domain(row) for row in self.session.scalars(stmt).all()]

    def count(self) -> int:
        return self.session.scalar(select(func.count()).select_from(OpportunityORM)) or 0


class CategoryRepository:
    """Categorías detectadas por oportunidad."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def replace(self, opportunity_id: int, categories: Sequence[DetectedCategory]) -> None:
        """Reemplaza las categorías de una oportunidad sin duplicarlas."""

        unique: dict[Category, DetectedCategory] = {}
        for item in categories:
            unique[item.category] = item

        self.session.execute(
            delete(OpportunityCategoryORM).where(
                OpportunityCategoryORM.opportunity_id == opportunity_id
            )
        )
        for item in unique.values():
            self.session.add(
                OpportunityCategoryORM(
                    opportunity_id=opportunity_id,
                    category=item.category.value,
                    matched_terms=list(item.matched_terms),
                    score=item.score,
                )
            )
        self.session.flush()

    def list_for(self, opportunity_id: int) -> list[DetectedCategory]:
        stmt = (
            select(OpportunityCategoryORM)
            .where(OpportunityCategoryORM.opportunity_id == opportunity_id)
            .order_by(OpportunityCategoryORM.category)
        )
        return [
            DetectedCategory(
                category=Category(row.category),
                matched_terms=tuple(row.matched_terms),
                score=row.score,
            )
            for row in self.session.scalars(stmt).all()
        ]


class EvaluationRepository:
    """Historial de evaluaciones, con una sola evaluación vigente."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def add(
        self,
        opportunity_id: int,
        assessment: ViabilityAssessment,
        *,
        make_current: bool = True,
    ) -> int:
        if make_current:
            self.session.execute(
                update(EvaluationORM)
                .where(
                    EvaluationORM.opportunity_id == opportunity_id,
                    EvaluationORM.is_current.is_(True),
                )
                .values(is_current=False)
            )
        row = EvaluationORM(
            opportunity_id=opportunity_id,
            viability=assessment.viability.value,
            score=assessment.score,
            reasons=list(assessment.reasons),
            data_gaps=list(assessment.data_gaps),
            confidence=assessment.confidence.value,
            rules_version=assessment.rules_version,
            evaluated_at=assessment.evaluated_at,
            is_current=make_current,
        )
        self.session.add(row)
        self.session.flush()
        return row.id

    def current(self, opportunity_id: int) -> ViabilityAssessment | None:
        stmt = select(EvaluationORM).where(
            EvaluationORM.opportunity_id == opportunity_id,
            EvaluationORM.is_current.is_(True),
        )
        row = self.session.scalar(stmt)
        if row is None:
            return None
        return ViabilityAssessment(
            viability=Viability(row.viability),
            score=row.score,
            reasons=tuple(row.reasons),
            data_gaps=tuple(row.data_gaps),
            confidence=Confidence(row.confidence),
            rules_version=row.rules_version,
            evaluated_at=row.evaluated_at,
        )

    def count(self, opportunity_id: int) -> int:
        stmt = (
            select(func.count())
            .select_from(EvaluationORM)
            .where(EvaluationORM.opportunity_id == opportunity_id)
        )
        return self.session.scalar(stmt) or 0


class CollectionRunRepository:
    """Trazabilidad de ejecuciones del futuro recolector."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def start(self, source: Source, *, started_at: datetime | None = None) -> int:
        row = CollectionRunORM(
            source=source.value,
            started_at=started_at or datetime.now(UTC),
            status="running",
        )
        self.session.add(row)
        self.session.flush()
        return row.id

    def latest_successful_at(self, source: Source) -> datetime | None:
        stmt = (
            select(CollectionRunORM.started_at)
            .where(
                CollectionRunORM.source == source.value,
                CollectionRunORM.status == "ok",
            )
            .order_by(CollectionRunORM.started_at.desc())
            .limit(1)
        )
        return self.session.scalar(stmt)

    def finish(
        self,
        run_id: int,
        *,
        status: str,
        finished_at: datetime | None = None,
        items_fetched: int = 0,
        items_new: int = 0,
        items_updated: int = 0,
        requests_used: int = 0,
        error: str | None = None,
    ) -> None:
        row = self.session.get(CollectionRunORM, run_id)
        if row is None:
            raise ValueError(f"Ejecución inexistente: {run_id}")
        row.status = status
        row.finished_at = finished_at or datetime.now(UTC)
        row.items_fetched = items_fetched
        row.items_new = items_new
        row.items_updated = items_updated
        row.requests_used = requests_used
        row.error = error
        self.session.flush()


class ApiUsageRepository:
    """Contador diario de solicitudes por fuente para respetar la cuota."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def record(self, day: date, source: Source, *, count: int = 1) -> int:
        if count <= 0:
            raise ValueError("count debe ser positivo")
        insert_stmt = sqlite_insert(ApiUsageORM).values(
            day=day,
            source=source.value,
            request_count=count,
        )
        stmt = insert_stmt.on_conflict_do_update(
            index_elements=[ApiUsageORM.day, ApiUsageORM.source],
            set_={"request_count": ApiUsageORM.request_count + count},
        )
        self.session.execute(stmt)
        self.session.flush()
        value = self.session.scalar(
            select(ApiUsageORM.request_count).where(
                ApiUsageORM.day == day,
                ApiUsageORM.source == source.value,
            )
        )
        return value or 0

    def get(self, day: date, source: Source) -> int:
        value = self.session.scalar(
            select(ApiUsageORM.request_count).where(
                ApiUsageORM.day == day,
                ApiUsageORM.source == source.value,
            )
        )
        return value or 0
