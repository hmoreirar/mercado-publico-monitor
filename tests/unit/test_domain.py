"""Pruebas del dominio puro."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError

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
from mpmonitor.domain.regions import Region, normalize_region, region_name

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (7, Region.MAULE),
        ("7", Region.MAULE),
        ("Región del Maule", Region.MAULE),
        ("Maule", Region.MAULE),
        ("VII", Region.MAULE),
        ("Región del Biobío", Region.BIOBIO),
        ("Bio Bio", Region.BIOBIO),
        ("Región Metropolitana de Santiago", Region.METROPOLITANA),
        ("RM", Region.METROPOLITANA),
        ("Ñuble", Region.NUBLE),
        ("Aysén", Region.AYSEN),
        ("Magallanes y Antártica Chilena", Region.MAGALLANES),
    ],
)
def test_normalize_region(value: str | int, expected: Region) -> None:
    assert normalize_region(value) is expected


@pytest.mark.parametrize("value", [None, "", "Región inexistente", 99, "0"])
def test_normalize_region_unknown(value: str | int | None) -> None:
    assert normalize_region(value) is None


def test_region_names() -> None:
    assert region_name(7) == "Región del Maule"
    assert region_name(99) is None
    assert Region.from_code(7) is Region.MAULE
    assert Region.from_code(99) is None
    assert Region.MAULE.label == "Región del Maule"


def test_budget_requires_amount_when_published() -> None:
    with pytest.raises(ValidationError):
        Budget(is_published=True)


def test_budget_rejects_negative_amount() -> None:
    with pytest.raises(ValidationError):
        Budget(amount=Decimal("-1"))


def test_budget_normalizes_currency() -> None:
    assert Budget(amount=Decimal("100"), currency="clp", is_published=True).currency == "CLP"


def test_buyer_rejects_invalid_region() -> None:
    with pytest.raises(ValidationError):
        Buyer(name="Organismo", region_code=99)


def test_buyer_resolves_region_name() -> None:
    buyer = Buyer(name="Organismo", region_code=7)
    assert buyer.resolved_region_name == "Región del Maule"


def test_opportunity_rejects_naive_datetime(
    make_opportunity: Callable[..., Opportunity],
) -> None:
    with pytest.raises(ValidationError):
        make_opportunity(first_seen_at=datetime(2026, 12, 3, 12, 0))


def test_opportunity_rejects_close_before_publication(
    make_opportunity: Callable[..., Opportunity],
) -> None:
    with pytest.raises(ValidationError):
        make_opportunity(
            published_at=datetime(2026, 12, 10, 12, 0, tzinfo=UTC),
            closes_at=datetime(2026, 12, 1, 12, 0, tzinfo=UTC),
        )


def test_opportunity_is_open(make_opportunity: Callable[..., Opportunity]) -> None:
    opportunity = make_opportunity()
    assert opportunity.is_open_at(NOW)
    assert opportunity.is_open_at(datetime(2026, 12, 9, 12, 0, tzinfo=UTC))


def test_opportunity_is_closed_by_date(make_opportunity: Callable[..., Opportunity]) -> None:
    opportunity = make_opportunity()
    assert not opportunity.is_open_at(datetime(2026, 12, 11, 12, 0, tzinfo=UTC))


def test_opportunity_is_closed_by_status(make_opportunity: Callable[..., Opportunity]) -> None:
    opportunity = make_opportunity(status=OpportunityStatus.CLOSED)
    assert not opportunity.is_open_at(NOW)


def test_opportunity_without_close_date_is_open(
    make_opportunity: Callable[..., Opportunity],
) -> None:
    opportunity = make_opportunity(closes_at=None)
    assert opportunity.is_open_at(NOW)


def test_opportunity_rejects_naive_moment(
    make_opportunity: Callable[..., Opportunity],
) -> None:
    with pytest.raises(ValueError):
        make_opportunity().is_open_at(datetime(2026, 12, 3, 12, 0))


def test_source_and_status_labels() -> None:
    assert Source.LICITACION.label == "Licitación"
    assert Source.COMPRA_AGIL.label == "Compra Ágil"
    assert OpportunityStatus.PUBLISHED.is_terminal is False
    assert OpportunityStatus.AWARDED.is_terminal is True
    assert OpportunityStatus.UNKNOWN.is_terminal is False


def test_detected_category_is_immutable() -> None:
    category = DetectedCategory(
        category=Category.DESARROLLO_WEB,
        matched_terms=("sitio web",),
        score=5,
    )
    assert category.category.label == "Desarrollo web"


def test_viability_assessment() -> None:
    assessment = ViabilityAssessment(
        viability=Viability.ALTA,
        score=85,
        reasons=("Desarrollo web acotado",),
        confidence=Confidence.ALTA,
        evaluated_at=NOW,
    )
    assert assessment.rules_version == "rules-v1"
    assert assessment.viability.label == "Alta"


def test_viability_assessment_requires_reasons() -> None:
    with pytest.raises(ValidationError):
        ViabilityAssessment(
            viability=Viability.MEDIA,
            score=50,
            reasons=(),
            evaluated_at=NOW,
        )
