"""Recolección manual y persistencia de oportunidades."""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import partial

from sqlalchemy.orm import Session

from mpmonitor.db.repositories import (
    ApiUsageRepository,
    CategoryRepository,
    CollectionRunRepository,
    OpportunityRepository,
)
from mpmonitor.domain.enums import Source
from mpmonitor.domain.models import Opportunity
from mpmonitor.services.relevance import RelevanceAssessment, RelevanceFilter
from mpmonitor.sources.compra_agil import CompraAgilClient
from mpmonitor.sources.compra_agil_adapter import to_domain_from_detail
from mpmonitor.sources.errors import SourceNotFoundError
from mpmonitor.sources.http import RequestBudget
from mpmonitor.sources.licitaciones import LicitacionesClient
from mpmonitor.sources.licitaciones_adapter import to_domain
from mpmonitor.sources.timezones import SANTIAGO, ensure_observed_at

logger = logging.getLogger(__name__)


@dataclass
class SourceCollectionResult:
    source: Source
    status: str = "ok"
    fetched: int = 0
    candidates: int = 0
    relevant: int = 0
    new: int = 0
    updated: int = 0
    skipped: int = 0
    requests: int = 0
    error: str | None = None


def _safe_error(exc: Exception) -> str:
    return f"{type(exc).__name__}: {exc}"[:1000]


class Collector:
    """Coordina clientes, filtro y repositorios.

    No programa ejecuciones ni envía notificaciones.
    """

    def __init__(
        self,
        session: Session,
        *,
        licitaciones: LicitacionesClient | None = None,
        compra_agil: CompraAgilClient | None = None,
        relevance: RelevanceFilter | None = None,
        budget: RequestBudget | None = None,
        lookback_hours: int = 24,
        overlap_minutes: int = 5,
    ) -> None:
        if lookback_hours < 1:
            raise ValueError("lookback_hours debe ser positivo")
        if overlap_minutes < 0:
            raise ValueError("overlap_minutes no puede ser negativo")
        self.session = session
        self.licitaciones = licitaciones
        self.compra_agil = compra_agil
        self.relevance = relevance or RelevanceFilter()
        self.budget = budget
        self.lookback_hours = lookback_hours
        self.overlap_minutes = overlap_minutes

    def run(
        self,
        sources: Sequence[Source] | None = None,
        *,
        full: bool = False,
        since: datetime | None = None,
        dry_run: bool = False,
        max_pages: int | None = None,
        limit: int | None = None,
        now: datetime | None = None,
    ) -> list[SourceCollectionResult]:
        moment = ensure_observed_at(now or datetime.now(UTC), source="collector")
        selected = tuple(sources or (Source.LICITACION, Source.COMPRA_AGIL))
        if limit is not None and limit < 1:
            raise ValueError("limit debe ser positivo")

        results: list[SourceCollectionResult] = []
        for source in selected:
            if source is Source.LICITACION:
                operation = partial(
                    self._collect_licitaciones,
                    full=full,
                    dry_run=dry_run,
                    limit=limit,
                )
            elif source is Source.COMPRA_AGIL:
                operation = partial(
                    self._collect_compra_agil,
                    since=since,
                    dry_run=dry_run,
                    max_pages=max_pages,
                    limit=limit,
                )
            else:
                raise ValueError(f"Fuente no soportada: {source}")
            results.append(self._run_source(source, operation, moment, dry_run))
        return results

    def _run_source(
        self,
        source: Source,
        operation: Callable[[datetime, SourceCollectionResult], None],
        moment: datetime,
        dry_run: bool,
    ) -> SourceCollectionResult:
        result = SourceCollectionResult(source=source)
        runs = CollectionRunRepository(self.session)
        run_id: int | None = None
        if not dry_run:
            run_id = runs.start(source, started_at=moment)
            self.session.commit()

        requests_before = self.budget.used if self.budget else 0
        try:
            operation(moment, result)
            result.status = "ok"
        except Exception as exc:
            self.session.rollback()
            result.status = "partial" if result.fetched else "failed"
            result.error = _safe_error(exc)
            logger.warning(
                "Recolección source=%s status=%s error=%s",
                source.value,
                result.status,
                result.error,
            )
        finally:
            result.requests = self.budget.used - requests_before if self.budget else 0
            if run_id is not None:
                runs.finish(
                    run_id,
                    status=result.status,
                    finished_at=datetime.now(UTC),
                    items_fetched=result.fetched,
                    items_new=result.new,
                    items_updated=result.updated,
                    requests_used=result.requests,
                    error=result.error,
                )
                self.session.commit()
            if not dry_run and result.requests > 0:
                usage_day = moment.astimezone(SANTIAGO).date()
                ApiUsageRepository(self.session).record(
                    usage_day,
                    source,
                    count=result.requests,
                )
                self.session.commit()
        return result

    def _collect_licitaciones(
        self,
        moment: datetime,
        result: SourceCollectionResult,
        *,
        full: bool,
        dry_run: bool,
        limit: int | None,
    ) -> None:
        if self.licitaciones is None:
            raise ValueError("No se configuró el cliente de Licitaciones")
        listing = self.licitaciones.list_active()
        result.fetched += len(listing.items)

        for summary in listing.items:
            if limit is not None and result.candidates >= limit:
                break
            if not full and not self.relevance.title_may_match(summary.nombre):
                result.skipped += 1
                continue
            try:
                detail = self.licitaciones.get_detail(summary.codigo)
            except SourceNotFoundError:
                result.skipped += 1
                continue
            result.fetched += 1
            result.candidates += 1
            opportunity = to_domain(detail, observed_at=moment)
            assessment = self.relevance.assess(opportunity)
            if not assessment.is_relevant:
                result.skipped += 1
                continue
            self._persist(opportunity, assessment, moment, dry_run, result)

    def _collect_compra_agil(
        self,
        moment: datetime,
        result: SourceCollectionResult,
        *,
        since: datetime | None,
        dry_run: bool,
        max_pages: int | None,
        limit: int | None,
    ) -> None:
        if self.compra_agil is None:
            raise ValueError("No se configuró el cliente de Compra Ágil")
        start = self._compra_agil_start(since, moment)
        if start >= moment:
            raise ValueError("El rango de cambios de Compra Ágil está vacío")

        pages = self.compra_agil.iter_pages(
            cambio_desde=start,
            cambio_hasta=moment,
            estado="publicada",
            page_size=50,
            max_pages=max_pages,
        )
        for page in pages:
            result.fetched += len(page.items)
            for summary in page.items:
                if limit is not None and result.candidates >= limit:
                    return
                if not self.relevance.title_may_match(summary.nombre):
                    result.skipped += 1
                    continue
                try:
                    detail = self.compra_agil.get_detail(summary.codigo)
                except SourceNotFoundError:
                    result.skipped += 1
                    continue
                result.fetched += 1
                result.candidates += 1
                opportunity = to_domain_from_detail(detail, observed_at=moment)
                assessment = self.relevance.assess(opportunity)
                if not assessment.is_relevant:
                    result.skipped += 1
                    continue
                self._persist(opportunity, assessment, moment, dry_run, result)

    def _compra_agil_start(self, since: datetime | None, moment: datetime) -> datetime:
        if since is not None:
            return ensure_observed_at(since, source="collector")
        last = CollectionRunRepository(self.session).latest_successful_at(Source.COMPRA_AGIL)
        if last is not None:
            return last - timedelta(minutes=self.overlap_minutes)
        return moment - timedelta(hours=self.lookback_hours)

    def _persist(
        self,
        opportunity: Opportunity,
        assessment: RelevanceAssessment,
        moment: datetime,
        dry_run: bool,
        result: SourceCollectionResult,
    ) -> None:
        if dry_run:
            result.relevant += 1
            return
        repository = OpportunityRepository(self.session)
        existing = repository.get(opportunity.source, opportunity.external_id)
        enriched = opportunity.model_copy(
            update={
                "work_mode": assessment.work_mode,
                "relevance_score": assessment.score,
            }
        )
        repository.upsert(enriched, now=moment)
        db_id = repository.get_db_id(opportunity.source, opportunity.external_id)
        if db_id is None:
            raise RuntimeError("No se pudo recuperar el ID de la oportunidad persistida")
        CategoryRepository(self.session).replace(db_id, assessment.categories)
        self.session.commit()
        result.relevant += 1
        if existing is None:
            result.new += 1
        else:
            result.updated += 1
