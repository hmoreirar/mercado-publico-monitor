"""Pruebas de repositorios e idempotencia."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy.orm import Session

from mpmonitor.db.models import CollectionRunORM
from mpmonitor.db.repositories import (
    ApiUsageRepository,
    CategoryRepository,
    CollectionRunRepository,
    EvaluationRepository,
    OpportunityRepository,
)
from mpmonitor.domain.enums import (
    Category,
    Confidence,
    OpportunityStatus,
    Source,
    Viability,
)
from mpmonitor.domain.models import (
    Budget,
    Buyer,
    DetectedCategory,
    Opportunity,
    ViabilityAssessment,
)

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)
LATER = NOW + timedelta(hours=1)


def test_upsert_inserts_once(
    session: Session,
    make_opportunity: Callable[..., Opportunity],
) -> None:
    repository = OpportunityRepository(session)
    opportunity = make_opportunity()

    stored = repository.upsert(opportunity, now=NOW)

    assert repository.count() == 1
    assert stored.source is Source.LICITACION
    assert stored.external_id == "1000-27-LP26"
    assert stored.buyer.region_code == 7
    assert stored.budget.amount == Decimal("25000000")


def test_upsert_preserves_first_seen_and_updates(
    session: Session,
    make_opportunity: Callable[..., Opportunity],
) -> None:
    repository = OpportunityRepository(session)
    original = make_opportunity()
    repository.upsert(original, now=NOW)

    changed = make_opportunity(
        title="Nuevo título actualizado",
        status=OpportunityStatus.CLOSED,
        first_seen_at=LATER,
        last_checked_at=LATER,
        budget=Budget(amount=Decimal("30000000"), currency="CLP", is_published=True),
    )
    stored = repository.upsert(changed, now=LATER)

    assert repository.count() == 1
    assert stored.title == "Nuevo título actualizado"
    assert stored.status is OpportunityStatus.CLOSED
    assert stored.budget.amount == Decimal("30000000")
    assert stored.first_seen_at == NOW
    assert stored.last_checked_at == LATER
    assert stored.last_changed_at == LATER


def test_upsert_same_content_does_not_change_last_changed(
    session: Session,
    make_opportunity: Callable[..., Opportunity],
) -> None:
    repository = OpportunityRepository(session)
    repository.upsert(make_opportunity(), now=NOW)

    same_content = make_opportunity(last_checked_at=LATER)
    stored = repository.upsert(same_content, now=LATER)

    assert repository.count() == 1
    assert stored.last_checked_at == LATER
    assert stored.last_changed_at is None


def test_upsert_keeps_closed_opportunity_historical(
    session: Session,
    make_opportunity: Callable[..., Opportunity],
) -> None:
    repository = OpportunityRepository(session)
    opportunity = make_opportunity(status=OpportunityStatus.CLOSED)

    stored = repository.upsert(opportunity, now=NOW)

    assert stored.status is OpportunityStatus.CLOSED
    assert repository.list_active(moment=NOW) == []
    assert repository.count() == 1


def test_list_active_filters_by_region(
    session: Session,
    make_opportunity: Callable[..., Opportunity],
) -> None:
    repository = OpportunityRepository(session)
    maulino = make_opportunity()
    metropolitano = make_opportunity(
        external_id="1000-28-LP26",
        buyer=Buyer(
            code="9999",
            name="Organismo de Santiago",
            region_code=13,
            region_name="Región Metropolitana de Santiago",
        ),
    )
    repository.upsert(maulino, now=NOW)
    repository.upsert(metropolitano, now=NOW)

    assert len(repository.list_active(moment=NOW)) == 2
    assert len(repository.list_active(moment=NOW, region_code=7)) == 1
    assert repository.list_active(moment=NOW, region_code=7)[0].external_id == "1000-27-LP26"


def test_list_active_excludes_expired_opportunity(
    session: Session,
    make_opportunity: Callable[..., Opportunity],
) -> None:
    repository = OpportunityRepository(session)
    repository.upsert(make_opportunity(), now=NOW)

    after_close = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
    assert repository.list_active(moment=after_close) == []


def test_category_repository_replaces_without_duplicates(
    session: Session,
    make_opportunity: Callable[..., Opportunity],
) -> None:
    opportunities = OpportunityRepository(session)
    categories = CategoryRepository(session)
    opportunities.upsert(make_opportunity(), now=NOW)
    opportunity_id = opportunities.get_db_id(Source.LICITACION, "1000-27-LP26")
    assert opportunity_id is not None

    categories.replace(
        opportunity_id,
        [
            DetectedCategory(
                category=Category.DESARROLLO_WEB,
                matched_terms=("sitio web", "portal"),
                score=8,
            ),
            DetectedCategory(
                category=Category.SOFTWARE_A_MEDIDA,
                matched_terms=("software a medida",),
                score=6,
            ),
        ],
    )
    categories.replace(
        opportunity_id,
        [
            DetectedCategory(
                category=Category.DESARROLLO_WEB,
                matched_terms=("portal web",),
                score=9,
            )
        ],
    )

    stored = categories.list_for(opportunity_id)
    assert len(stored) == 1
    assert stored[0].category is Category.DESARROLLO_WEB
    assert stored[0].score == 9
    assert stored[0].matched_terms == ("portal web",)


def test_evaluation_repository_keeps_single_current(
    session: Session,
    make_opportunity: Callable[..., Opportunity],
) -> None:
    opportunities = OpportunityRepository(session)
    evaluations = EvaluationRepository(session)
    opportunities.upsert(make_opportunity(), now=NOW)
    opportunity_id = opportunities.get_db_id(Source.LICITACION, "1000-27-LP26")
    assert opportunity_id is not None

    first = ViabilityAssessment(
        viability=Viability.ALTA,
        score=85,
        reasons=("Desarrollo web acotado",),
        confidence=Confidence.ALTA,
        evaluated_at=NOW,
    )
    second = ViabilityAssessment(
        viability=Viability.MEDIA,
        score=60,
        reasons=("Requiere integración con sistemas existentes",),
        data_gaps=("Garantías no verificables desde la API",),
        confidence=Confidence.MEDIA,
        evaluated_at=LATER,
    )
    evaluations.add(opportunity_id, first)
    evaluations.add(opportunity_id, second)

    current = evaluations.current(opportunity_id)
    assert evaluations.count(opportunity_id) == 2
    assert current is not None
    assert current.viability is Viability.MEDIA
    assert current.data_gaps == ("Garantías no verificables desde la API",)


def test_collection_run_repository(session: Session) -> None:
    runs = CollectionRunRepository(session)
    run_id = runs.start(Source.LICITACION, started_at=NOW)
    runs.finish(
        run_id,
        status="ok",
        finished_at=LATER,
        items_fetched=10,
        items_new=3,
        items_updated=2,
        requests_used=12,
    )

    row = session.get(CollectionRunORM, run_id)
    assert row is not None
    assert row.status == "ok"
    assert row.items_fetched == 10
    assert row.requests_used == 12


def test_api_usage_repository_increments(session: Session) -> None:
    usage = ApiUsageRepository(session)
    today = NOW.date()

    assert usage.get(today, Source.LICITACION) == 0
    assert usage.record(today, Source.LICITACION) == 1
    assert usage.record(today, Source.LICITACION, count=4) == 5
    assert usage.get(today, Source.LICITACION) == 5
    assert usage.get(today, Source.COMPRA_AGIL) == 0
