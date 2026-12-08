"""Pruebas del cliente y adaptador de Licitaciones API v1."""

from __future__ import annotations

import copy
from collections.abc import Callable
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import httpx
import pytest

from mpmonitor.domain.enums import OpportunityStatus, Source
from mpmonitor.sources.errors import (
    APIConcurrencyError,
    AuthenticationError,
    InvalidResponseError,
    MissingTicketError,
    SourceNotFoundError,
)
from mpmonitor.sources.http import HttpTransport, RetryPolicy
from mpmonitor.sources.licitaciones import LicitacionesClient
from mpmonitor.sources.licitaciones_adapter import to_domain

TICKET = "SUPER-SECRET-TICKET"


def _client(
    handler: Callable[[httpx.Request], httpx.Response],
    *,
    retry_policy: RetryPolicy | None = None,
    sleep: Callable[[float], None] = lambda _: None,
) -> LicitacionesClient:
    transport = HttpTransport(
        base_url="https://api.mercadopublico.cl",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        min_interval_seconds=0,
    )
    return LicitacionesClient(
        ticket=TICKET,
        transport=transport,
        retry_policy=retry_policy or RetryPolicy(max_attempts=1),
        sleep=sleep,
    )


def _json_response(payload: Any, status: int = 200) -> httpx.Response:
    return httpx.Response(status, json=payload)


def test_list_by_date_uses_documented_parameters(
    load_fixture: Callable[[str], Any],
) -> None:
    payload = load_fixture("licitaciones_list.json")
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(dict(request.url.params))
        return _json_response(payload)

    client = _client(handler)
    listing = client.list_by_date(date(2026, 12, 3))

    assert len(listing.items) == 2
    assert seen["fecha"] == "03122026"
    assert seen["ticket"] == TICKET
    assert "codigo" not in seen
    assert listing.items[0].codigo == "1234-5-LE26"
    assert listing.items[1].fecha_cierre is None


def test_list_active_uses_estado_activas(
    load_fixture: Callable[[str], Any],
) -> None:
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(dict(request.url.params))
        return _json_response(load_fixture("licitaciones_list.json"))

    client = _client(handler)
    listing = client.list_active()

    assert seen["estado"] == "activas"
    assert seen["ticket"] == TICKET
    assert len(listing.items) == 2


def test_detail_normalizes_domain(
    load_fixture: Callable[[str], Any],
) -> None:
    payload = load_fixture("licitaciones_detail.json")
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(dict(request.url.params))
        return _json_response(payload)

    client = _client(handler)
    detail = client.get_detail("1234-5-LE26")
    observed = datetime(2026, 12, 3, 15, 0, tzinfo=UTC)
    opportunity = to_domain(detail, observed_at=observed)

    assert seen["codigo"] == "1234-5-LE26"
    assert seen["ticket"] == TICKET
    assert opportunity.source is Source.LICITACION
    assert opportunity.external_id == "1234-5-LE26"
    assert opportunity.buyer.name == "MUNICIPALIDAD DE TALCA"
    assert opportunity.buyer.region_code == 7
    assert opportunity.buyer.region_name == "Región del Maule"
    assert opportunity.buyer.commune == "Talca"
    assert opportunity.modality == "LE"
    assert opportunity.status is OpportunityStatus.PUBLISHED
    assert opportunity.source_status == "5"
    assert opportunity.budget.amount == Decimal("25000000")
    assert opportunity.budget.currency == "CLP"
    assert opportunity.budget.is_published is True
    assert opportunity.budget.kind == "presupuesto_disponible"
    assert str(opportunity.official_url) == (
        "https://www.mercadopublico.cl/Procurement/Modules/RFB/"
        "DetailsAcquisition.aspx?idlicitacion=1234-5-LE26"
    )
    assert opportunity.first_seen_at == observed
    assert opportunity.last_checked_at == observed
    assert opportunity.raw_data["CodigoExterno"] == "1234-5-LE26"


def test_naive_dates_are_interpreted_as_santiago(
    load_fixture: Callable[[str], Any],
) -> None:
    payload = load_fixture("licitaciones_detail.json")

    def handler(request: httpx.Request) -> httpx.Response:
        return _json_response(payload)

    detail = _client(handler).get_detail("1234-5-LE26")
    opportunity = to_domain(detail, observed_at=datetime(2026, 12, 3, tzinfo=UTC))

    assert opportunity.published_at == datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
    assert opportunity.closes_at == datetime(2026, 12, 10, 18, 0, tzinfo=UTC)


def test_zero_budget_is_not_none(
    load_fixture: Callable[[str], Any],
) -> None:
    payload = copy.deepcopy(load_fixture("licitaciones_detail.json"))
    payload["Listado"][0]["MontoEstimado"] = 0
    payload["Listado"][0]["VisibilidadMonto"] = 1

    def handler(request: httpx.Request) -> httpx.Response:
        return _json_response(payload)

    opportunity = to_domain(
        _client(handler).get_detail("1234-5-LE26"),
        observed_at=datetime(2026, 12, 3, tzinfo=UTC),
    )
    assert opportunity.budget.amount == Decimal("0")
    assert opportunity.budget.is_published is True


def test_missing_budget_is_none(
    load_fixture: Callable[[str], Any],
) -> None:
    payload = copy.deepcopy(load_fixture("licitaciones_detail.json"))
    payload["Listado"][0]["MontoEstimado"] = None
    payload["Listado"][0]["VisibilidadMonto"] = 0

    def handler(request: httpx.Request) -> httpx.Response:
        return _json_response(payload)

    opportunity = to_domain(
        _client(handler).get_detail("1234-5-LE26"),
        observed_at=datetime(2026, 12, 3, tzinfo=UTC),
    )
    assert opportunity.budget.amount is None
    assert opportunity.budget.is_published is False


def test_missing_region_is_not_invented(
    load_fixture: Callable[[str], Any],
) -> None:
    payload = copy.deepcopy(load_fixture("licitaciones_detail.json"))
    payload["Listado"][0]["Comprador"]["RegionUnidad"] = "Región desconocida"

    def handler(request: httpx.Request) -> httpx.Response:
        return _json_response(payload)

    opportunity = to_domain(
        _client(handler).get_detail("1234-5-LE26"),
        observed_at=datetime(2026, 12, 3, tzinfo=UTC),
    )
    assert opportunity.buyer.region_code is None
    assert opportunity.buyer.region_name == "Región desconocida"


def test_missing_dates_are_absent(
    load_fixture: Callable[[str], Any],
) -> None:
    payload = copy.deepcopy(load_fixture("licitaciones_detail.json"))
    payload["Listado"][0]["Fechas"] = None
    payload["Listado"][0]["FechaCierre"] = None

    def handler(request: httpx.Request) -> httpx.Response:
        return _json_response(payload)

    opportunity = to_domain(
        _client(handler).get_detail("1234-5-LE26"),
        observed_at=datetime(2026, 12, 3, tzinfo=UTC),
    )
    assert opportunity.published_at is None
    assert opportunity.closes_at is None


def test_body_error_203_is_authentication(
    load_fixture: Callable[[str], Any],
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return _json_response(load_fixture("licitaciones_error_203.json"), status=203)

    client = _client(handler)
    with pytest.raises(AuthenticationError) as raised:
        client.list_active()
    assert TICKET not in str(raised.value)


def test_concurrency_error_is_retried(
    load_fixture: Callable[[str], Any],
) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return _json_response(load_fixture("licitaciones_error_10500.json"))
        return _json_response(load_fixture("licitaciones_list.json"))

    sleeps: list[float] = []
    client = _client(
        handler,
        retry_policy=RetryPolicy(max_attempts=2, base_delay_seconds=0.5),
        sleep=sleeps.append,
    )
    listing = client.list_active()

    assert calls == 2
    assert len(listing.items) == 2
    assert sleeps == [0.5]


def test_concurrency_error_exhausts_retries(
    load_fixture: Callable[[str], Any],
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return _json_response(load_fixture("licitaciones_error_10500.json"))

    client = _client(
        handler,
        retry_policy=RetryPolicy(max_attempts=2, base_delay_seconds=0),
    )
    with pytest.raises(APIConcurrencyError):
        client.list_active()


def test_missing_listado_with_nonzero_count_is_invalid() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return _json_response({"Cantidad": 2, "Version": "v1"})

    client = _client(handler)
    with pytest.raises(InvalidResponseError):
        client.list_active()


def test_empty_listado_is_valid() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return _json_response({"Cantidad": 0, "Listado": [], "Version": "v1"})

    listing = _client(handler).list_active()
    assert listing.items == ()


def test_detail_not_found() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return _json_response({"Cantidad": 0, "Listado": []})

    with pytest.raises(SourceNotFoundError):
        _client(handler).get_detail("9999-1-LE26")


def test_missing_ticket_fails_before_http() -> None:
    with pytest.raises(MissingTicketError):
        LicitacionesClient(ticket="")


def test_invalid_date_raises_invalid_response(
    load_fixture: Callable[[str], Any],
) -> None:
    payload = copy.deepcopy(load_fixture("licitaciones_detail.json"))
    payload["Listado"][0]["Fechas"]["FechaCierre"] = "fecha-inválida"

    def handler(request: httpx.Request) -> httpx.Response:
        return _json_response(payload)

    detail = _client(handler).get_detail("1234-5-LE26")
    with pytest.raises(InvalidResponseError):
        to_domain(detail, observed_at=datetime(2026, 12, 3, tzinfo=UTC))


def test_closed_status_mapping(
    load_fixture: Callable[[str], Any],
) -> None:
    payload = copy.deepcopy(load_fixture("licitaciones_detail.json"))
    payload["Listado"][0]["CodigoEstado"] = 6

    def handler(request: httpx.Request) -> httpx.Response:
        return _json_response(payload)

    opportunity = to_domain(
        _client(handler).get_detail("1234-5-LE26"),
        observed_at=datetime(2026, 12, 3, tzinfo=UTC),
    )
    assert opportunity.status is OpportunityStatus.CLOSED
    assert opportunity.is_open_at(datetime(2026, 12, 3, tzinfo=UTC)) is False
