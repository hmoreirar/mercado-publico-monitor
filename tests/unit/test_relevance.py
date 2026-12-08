"""Pruebas del filtro determinista de relevancia."""

from __future__ import annotations

from collections.abc import Callable

from mpmonitor.domain.enums import Category, WorkMode
from mpmonitor.domain.models import Buyer, Opportunity
from mpmonitor.services.relevance import RelevanceFilter, normalize_text


def test_normalize_text() -> None:
    assert normalize_text("  Aplicación WEB, gestión  ") == "aplicacion web gestion"


def test_web_development_matches(make_opportunity: Callable[..., Opportunity]) -> None:
    opportunity = make_opportunity(
        title="Desarrollo de aplicación web para gestión de solicitudes",
        description="",
    )
    result = RelevanceFilter().assess(opportunity)

    assert result.is_relevant is True
    assert result.score >= 5
    assert any(item.category is Category.APLICACIONES_WEB for item in result.categories)


def test_non_technology_is_not_relevant(make_opportunity: Callable[..., Opportunity]) -> None:
    opportunity = make_opportunity(
        title="Servicio de aseo para oficinas",
        description="Limpieza diaria de dependencias municipales",
    )
    result = RelevanceFilter().assess(opportunity)

    assert result.is_relevant is False
    assert result.categories == ()
    assert result.score == 0


def test_negative_term_reduces_score(make_opportunity: Callable[..., Opportunity]) -> None:
    opportunity = make_opportunity(
        title="Software para servicio de aseo",
        description="",
        buyer=Buyer(name="Organismo de Santiago", region_code=13),
    )
    result = RelevanceFilter().assess(opportunity)

    assert result.is_relevant is False
    assert result.score < 6
    assert any("negativos" in reason for reason in result.reasons)


def test_maule_adds_priority(make_opportunity: Callable[..., Opportunity]) -> None:
    title = "Desarrollo de plataforma web"
    maulino = make_opportunity(
        title=title,
        buyer=Buyer(name="Municipalidad de Talca", region_code=7),
    )
    metropolitano = make_opportunity(
        title=title,
        buyer=Buyer(name="Organismo de Santiago", region_code=13),
    )

    filter_ = RelevanceFilter()
    maulino_result = filter_.assess(maulino)
    metropolitano_result = filter_.assess(metropolitano)

    assert maulino_result.score == metropolitano_result.score + 2
    assert any("Maule" in reason for reason in maulino_result.reasons)


def test_remote_work_mode(make_opportunity: Callable[..., Opportunity]) -> None:
    opportunity = make_opportunity(
        title="Desarrollo de software",
        description="Ejecución remota con reuniones online.",
    )
    result = RelevanceFilter().assess(opportunity)
    assert result.work_mode is WorkMode.REMOTE
    assert any("remota" in reason for reason in result.reasons)


def test_onsite_work_mode(make_opportunity: Callable[..., Opportunity]) -> None:
    opportunity = make_opportunity(
        title="Soporte informático",
        description="Trabajo presencial en dependencias del organismo.",
    )
    result = RelevanceFilter().assess(opportunity)
    assert result.work_mode is WorkMode.ONSITE


def test_hybrid_work_mode(make_opportunity: Callable[..., Opportunity]) -> None:
    opportunity = make_opportunity(
        title="Desarrollo web",
        description="Trabajo remoto y visita a terreno.",
    )
    result = RelevanceFilter().assess(opportunity)
    assert result.work_mode is WorkMode.HYBRID


def test_unknown_work_mode(make_opportunity: Callable[..., Opportunity]) -> None:
    opportunity = make_opportunity(
        title="Desarrollo web",
        description="Implementación de portal.",
    )
    result = RelevanceFilter().assess(opportunity)
    assert result.work_mode is WorkMode.UNKNOWN


def test_negated_remote_is_not_remote(make_opportunity: Callable[..., Opportunity]) -> None:
    opportunity = make_opportunity(
        title="Desarrollo web",
        description="No remoto. Trabajo en dependencias.",
    )
    result = RelevanceFilter().assess(opportunity)
    assert result.work_mode is WorkMode.ONSITE


def test_items_text_detects_software(make_opportunity: Callable[..., Opportunity]) -> None:
    opportunity = make_opportunity(
        title="Servicio especializado",
        description="",
        raw_data={
            "Items": {
                "Listado": [
                    {
                        "NombreProducto": "Servicios de desarrollo de software",
                        "Categoria": "Software de desarrollo",
                        "Descripcion": "Software a medida",
                    }
                ]
            }
        },
    )
    result = RelevanceFilter().assess(opportunity)
    assert result.is_relevant is True
    assert any(item.category is Category.SOFTWARE_A_MEDIDA for item in result.categories)


def test_compra_agil_products_text(make_opportunity: Callable[..., Opportunity]) -> None:
    opportunity = make_opportunity(
        title="Servicio especializado",
        description="",
        raw_data={
            "productos_solicitados": [
                {
                    "nombre": "Servicios de desarrollo de software",
                    "descripcion": "Aplicación web a medida",
                }
            ]
        },
    )
    result = RelevanceFilter().assess(opportunity)
    assert result.is_relevant is True


def test_title_prefilter(make_opportunity: Callable[..., Opportunity]) -> None:
    filter_ = RelevanceFilter()
    assert filter_.title_may_match("DESARROLLO DE PLATAFORMA WEB") is True
    assert filter_.title_may_match("Servicio de aseo") is False


def test_threshold_is_configurable(make_opportunity: Callable[..., Opportunity]) -> None:
    opportunity = make_opportunity(title="Software", description="")
    assert RelevanceFilter(min_score=5).assess(opportunity).is_relevant is True
    assert RelevanceFilter(min_score=99).assess(opportunity).is_relevant is False
