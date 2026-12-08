"""Pruebas del cliente y adaptador de Compra Ágil API v2."""

from __future__ import annotations

import copy
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import httpx
import pytest

from mpmonitor.domain.enums import OpportunityStatus, Source
from mpmonitor.sources.compra_agil import CompraAgilClient
from mpmonitor.sources.compra_agil_adapter import to_domain_from_detail, to_domain_from_list
from mpmonitor.sources.errors import (
    AuthenticationError,
    InvalidResponseError,
    MissingTicketError,
    QuotaExhaustedError,
    SourceHTTPError,
    SourceNotFoundError,
)
from mpmonitor.sources.http import HttpTransport, RetryPolicy

TICKET = "SUPER-SECRET-TICKET"


def _client(
    handler: Callable[[httpx.Request], httpx.Response],
    *,
    retry_policy: RetryPolicy | None = None,
    sleep: Callable[[float], None] = lambda _: None,
) -> CompraAgilClient:
    transport = HttpTransport(
        base_url="https://api2.mercadopublico.cl",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        min_interval_seconds=0,
    )
    return CompraAgilClient(
        ticket=TICKET,
        transport=transport,
        retry_policy=retry_policy or RetryPolicy(max_attempts=1),
        sleep=sleep,
    )


def _json_response(payload: Any, status: int = 200) -> httpx.Response:
    return httpx.Response(status, json=payload)


def test_list_uses_official_parameter_names(
    load_fixture: Callable[[str], Any],
) -> None:
    payload = load_fixture("compra_agil_list.json")
    seen: list[tuple[str, str]] = []
    header_ticket: str | None = None

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal header_ticket
        seen.extend(request.url.params.multi_items())
        header_ticket = request.headers.get("ticket")
        return _json_response(payload)

    client = _client(handler)
    listing = client.list(
        publicado_desde=datetime(2026, 12, 1, 9, 0),  # naive: Santiago
        estado=["publicada", "cerrada"],
        region=[7, 13],
        page=2,
        page_size=3,
    )

    values = dict(seen)
    assert values["publicado_desde"] == "2026-12-01T12:00:00Z"
    assert values["estado"] == "publicada,cerrada"
    assert values["numero_pagina"] == "2"
    assert values["tamano_pagina"] == "3"
    assert "page" not in values
    assert "page_size" not in values
    assert request_regions(seen) == ["7", "13"]
    assert header_ticket == TICKET
    assert len(listing.items) == 2
    assert listing.pagination is not None
    assert listing.pagination.total_paginas == 2


def request_regions(items: list[tuple[str, str]]) -> list[str]:
    return [value for key, value in items if key == "region"]


def test_list_id_and_ttl_parameters(
    load_fixture: Callable[[str], Any],
) -> None:
    seen: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.extend(request.url.params.multi_items())
        return _json_response(load_fixture("compra_agil_list.json"))

    _client(handler).list(id="1057539-228-COT26", ttl_cambio_ms=300000)
    values = dict(seen)
    assert values["id"] == "1057539-228-COT26"
    assert values["ttl_cambio_ms"] == "300000"


def test_oc_emitida_is_accepted_as_documented_state(
    load_fixture: Callable[[str], Any],
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["estado"] == "oc_emitida"
        return _json_response(load_fixture("compra_agil_list.json"))

    _client(handler).list(estado="oc_emitida")


def test_ttl_and_change_range_are_exclusive() -> None:
    with pytest.raises(ValueError):
        _client(lambda request: httpx.Response(200, json={})).list(
            ttl_cambio_ms=300000,
            cambio_desde=datetime(2026, 12, 1, tzinfo=UTC),
        )


def test_list_adapter_normalizes_summary(
    load_fixture: Callable[[str], Any],
) -> None:
    payload = load_fixture("compra_agil_list.json")

    def handler(request: httpx.Request) -> httpx.Response:
        return _json_response(payload)

    listing = _client(handler).list()
    first = to_domain_from_list(
        listing.items[0],
        raw=payload["payload"]["items"][0],
        observed_at=datetime(2026, 12, 3, tzinfo=UTC),
    )

    assert first.source is Source.COMPRA_AGIL
    assert first.external_id == "1057539-228-COT26"
    assert first.modality == "Compra Ágil"
    assert first.status is OpportunityStatus.PUBLISHED
    assert first.buyer.region_code == 7
    assert first.buyer.region_name == "Maule"
    assert first.budget.amount == Decimal("12000000")
    assert first.budget.currency == "CLP"
    assert first.budget.is_published is True
    assert first.description is None
    assert str(first.official_url) == (
        "https://buscador.mercadopublico.cl/ficha?code=1057539-228-COT26"
    )


def test_list_adapter_keeps_unknown_budget_absent(
    load_fixture: Callable[[str], Any],
) -> None:
    payload = load_fixture("compra_agil_list.json")

    def handler(request: httpx.Request) -> httpx.Response:
        return _json_response(payload)

    listing = _client(handler).list()
    second = to_domain_from_list(
        listing.items[1],
        raw=payload["payload"]["items"][1],
        observed_at=datetime(2026, 12, 3, tzinfo=UTC),
    )
    assert second.budget.amount is None
    assert second.budget.is_published is False


def test_detail_adapter(
    load_fixture: Callable[[str], Any],
) -> None:
    payload = load_fixture("compra_agil_detail.json")
    seen_path = ""

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal seen_path
        seen_path = request.url.path
        return _json_response(payload)

    detail = _client(handler).get_detail("1057539-228-COT26")
    opportunity = to_domain_from_detail(
        detail,
        observed_at=datetime(2026, 12, 3, tzinfo=UTC),
    )

    assert seen_path == "/v2/compra-agil/1057539-228-COT26"
    assert opportunity.description == (
        "Desarrollo de aplicación web a medida, con integración a API "
        "institucional y panel de administración."
    )
    assert opportunity.budget.amount == Decimal("12000000")
    assert opportunity.budget.kind == "Disponible"
    assert opportunity.published_at == datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
    assert opportunity.closes_at == datetime(2026, 12, 5, 15, 0, tzinfo=UTC)
    assert opportunity.raw_data["codigo"] == "1057539-228-COT26"


def test_detail_zero_budget_is_not_none(
    load_fixture: Callable[[str], Any],
) -> None:
    payload = copy.deepcopy(load_fixture("compra_agil_detail.json"))
    payload["payload"]["presupuesto"]["monto_disponible"] = 0
    payload["payload"]["presupuesto"]["monto_disponible_clp"] = 0

    def handler(request: httpx.Request) -> httpx.Response:
        return _json_response(payload)

    opportunity = to_domain_from_detail(
        _client(handler).get_detail("1057539-228-COT26"),
        observed_at=datetime(2026, 12, 3, tzinfo=UTC),
    )
    assert opportunity.budget.amount == Decimal("0")
    assert opportunity.budget.is_published is True


def test_detail_missing_budget(
    load_fixture: Callable[[str], Any],
) -> None:
    payload = copy.deepcopy(load_fixture("compra_agil_detail.json"))
    payload["payload"]["presupuesto"] = None

    def handler(request: httpx.Request) -> httpx.Response:
        return _json_response(payload)

    opportunity = to_domain_from_detail(
        _client(handler).get_detail("1057539-228-COT26"),
        observed_at=datetime(2026, 12, 3, tzinfo=UTC),
    )
    assert opportunity.budget.amount is None


def test_detail_without_region_code_resolves_name(
    load_fixture: Callable[[str], Any],
) -> None:
    payload = copy.deepcopy(load_fixture("compra_agil_detail.json"))
    payload["payload"]["institucion"]["region"] = None

    def handler(request: httpx.Request) -> httpx.Response:
        return _json_response(payload)

    opportunity = to_domain_from_detail(
        _client(handler).get_detail("1057539-228-COT26"),
        observed_at=datetime(2026, 12, 3, tzinfo=UTC),
    )
    assert opportunity.buyer.region_code == 7
    assert opportunity.buyer.region_name == "Maule"


def test_detail_without_region_data_does_not_invent(
    load_fixture: Callable[[str], Any],
) -> None:
    payload = copy.deepcopy(load_fixture("compra_agil_detail.json"))
    payload["payload"]["institucion"]["region"] = None
    payload["payload"]["institucion"]["nombre_region"] = None

    def handler(request: httpx.Request) -> httpx.Response:
        return _json_response(payload)

    opportunity = to_domain_from_detail(
        _client(handler).get_detail("1057539-228-COT26"),
        observed_at=datetime(2026, 12, 3, tzinfo=UTC),
    )
    assert opportunity.buyer.region_code is None
    assert opportunity.buyer.region_name is None


def test_iter_pages(load_fixture: Callable[[str], Any]) -> None:
    page_one = load_fixture("compra_agil_list.json")
    page_two = copy.deepcopy(page_one)
    page_two["payload"]["items"] = page_two["payload"]["items"][:1]
    page_two["payload"]["paginacion"]["numero_pagina"] = 2

    pages: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        page = int(request.url.params["numero_pagina"])
        pages.append(page)
        return _json_response(page_one if page == 1 else page_two)

    listings = list(_client(handler).iter_pages(page_size=2))
    assert pages == [1, 2]
    assert len(listings) == 2
    assert listings[1].pagination is not None
    assert listings[1].pagination.numero_pagina == 2


def test_error_envelope_401(
    load_fixture: Callable[[str], Any],
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return _json_response(load_fixture("compra_agil_error_401.json"))

    with pytest.raises(AuthenticationError) as raised:
        _client(handler).list()
    assert TICKET not in str(raised.value)


def test_error_envelope_500_is_retried(
    load_fixture: Callable[[str], Any],
) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return _json_response(load_fixture("compra_agil_error_500.json"))

    client = _client(
        handler,
        retry_policy=RetryPolicy(max_attempts=2, base_delay_seconds=0),
    )
    with pytest.raises(SourceHTTPError):
        client.list()
    assert calls == 2


def test_http_429_is_not_retried() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(429, headers={"Retry-After": "60"}, json={})

    client = _client(
        handler,
        retry_policy=RetryPolicy(max_attempts=3, base_delay_seconds=0),
    )
    with pytest.raises(QuotaExhaustedError) as raised:
        client.list()
    assert calls == 1
    assert raised.value.retry_after == 60


def test_detail_404() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={})

    with pytest.raises(SourceNotFoundError):
        _client(handler).get_detail("9999-1-COT26")


def test_missing_ticket_fails_before_http() -> None:
    with pytest.raises(MissingTicketError):
        CompraAgilClient(ticket="")


def test_q_and_id_are_mutually_exclusive() -> None:
    with pytest.raises(ValueError):
        _client(lambda request: httpx.Response(200, json={})).list(q="software", id="x")


def test_page_size_limit() -> None:
    with pytest.raises(ValueError):
        _client(lambda request: httpx.Response(200, json={})).list(page_size=51)


def test_invalid_region() -> None:
    with pytest.raises(ValueError):
        _client(lambda request: httpx.Response(200, json={})).list(region=99)


def test_invalid_estado() -> None:
    with pytest.raises(ValueError):
        _client(lambda request: httpx.Response(200, json={})).list(estado="inventado")


def test_missing_items_is_invalid() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return _json_response({"success": "OK", "payload": {}, "errors": None})

    with pytest.raises(InvalidResponseError):
        _client(handler).list()


def test_invalid_json_response() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="no es json")

    with pytest.raises(InvalidResponseError):
        _client(handler).list()
