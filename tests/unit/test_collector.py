"""Pruebas de recolección, filtrado y persistencia."""

from __future__ import annotations

import copy
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from mpmonitor.db.models import CollectionRunORM
from mpmonitor.db.repositories import (
    ApiUsageRepository,
    CategoryRepository,
    EvaluationRepository,
    OpportunityRepository,
)
from mpmonitor.domain.enums import Source, WorkMode
from mpmonitor.services.collector import Collector
from mpmonitor.services.relevance import RelevanceFilter
from mpmonitor.sources.compra_agil import CompraAgilClient
from mpmonitor.sources.http import HttpTransport, RequestBudget, RetryPolicy
from mpmonitor.sources.licitaciones import LicitacionesClient
from mpmonitor.sources.timezones import SANTIAGO

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)
LATER = NOW + timedelta(hours=1)


def _licitaciones_client(
    handler: Callable[[httpx.Request], httpx.Response],
    budget: RequestBudget,
) -> LicitacionesClient:
    return LicitacionesClient(
        ticket="ticket",
        transport=HttpTransport(
            base_url="https://api.mercadopublico.cl",
            client=httpx.Client(transport=httpx.MockTransport(handler)),
            min_interval_seconds=0,
            budget=budget,
        ),
        retry_policy=RetryPolicy(max_attempts=1),
    )


def _compra_agil_client(
    handler: Callable[[httpx.Request], httpx.Response],
    budget: RequestBudget,
) -> CompraAgilClient:
    return CompraAgilClient(
        ticket="ticket",
        transport=HttpTransport(
            base_url="https://api2.mercadopublico.cl",
            client=httpx.Client(transport=httpx.MockTransport(handler)),
            min_interval_seconds=0,
            budget=budget,
        ),
        retry_policy=RetryPolicy(max_attempts=1),
    )


def _licitaciones_list(payload: dict[str, Any], *, title: str | None = None) -> dict[str, Any]:
    result = copy.deepcopy(payload)
    result["Listado"] = result["Listado"][:1]
    result["Cantidad"] = 1
    if title is not None:
        result["Listado"][0]["Nombre"] = title
    return result


def test_collect_licitaciones_persists_relevant(
    session: Session,
    load_fixture: Callable[[str], Any],
) -> None:
    list_payload = _licitaciones_list(load_fixture("licitaciones_list.json"))
    detail_payload = load_fixture("licitaciones_detail.json")
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        params = request.url.params
        if params.get("estado") == "activas":
            calls.append("list")
            return httpx.Response(200, json=list_payload)
        calls.append("detail")
        return httpx.Response(200, json=detail_payload)

    budget = RequestBudget(100)
    client = _licitaciones_client(handler, budget)
    collector = Collector(
        session,
        licitaciones=client,
        relevance=RelevanceFilter(min_score=5),
        budget=budget,
    )
    results = collector.run([Source.LICITACION], full=False, now=NOW)

    result = results[0]
    assert result.status == "ok"
    assert result.fetched == 2
    assert result.candidates == 1
    assert result.relevant == 1
    assert result.new == 1
    assert result.requests == 2
    assert calls == ["list", "detail"]

    opportunities = OpportunityRepository(session)
    stored = opportunities.get(Source.LICITACION, "1234-5-LE26")
    assert stored is not None
    assert stored.relevance_score >= 5
    assert stored.work_mode is WorkMode.UNKNOWN
    db_id = opportunities.get_db_id(Source.LICITACION, "1234-5-LE26")
    assert db_id is not None
    assert len(CategoryRepository(session).list_for(db_id)) >= 1
    assert ApiUsageRepository(session).get(NOW.astimezone(SANTIAGO).date(), Source.LICITACION) == 2

    run = session.scalar(select(CollectionRunORM).order_by(CollectionRunORM.id.desc()))
    assert run is not None
    assert run.status == "ok"
    assert run.items_new == 1


def test_collect_licitaciones_is_idempotent(
    session: Session,
    load_fixture: Callable[[str], Any],
) -> None:
    list_payload = _licitaciones_list(load_fixture("licitaciones_list.json"))
    detail_payload = load_fixture("licitaciones_detail.json")
    budget = RequestBudget(100)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.params.get("estado") == "activas":
            return httpx.Response(200, json=list_payload)
        return httpx.Response(200, json=detail_payload)

    collector = Collector(
        session,
        licitaciones=_licitaciones_client(handler, budget),
        relevance=RelevanceFilter(min_score=5),
        budget=budget,
    )
    collector.run([Source.LICITACION], now=NOW)
    first = OpportunityRepository(session).get(Source.LICITACION, "1234-5-LE26")
    assert first is not None
    first_seen = first.first_seen_at

    results = collector.run([Source.LICITACION], now=LATER)
    second = OpportunityRepository(session).get(Source.LICITACION, "1234-5-LE26")

    assert OpportunityRepository(session).count() == 1
    assert results[0].new == 0
    assert results[0].updated == 1
    assert second is not None
    assert second.first_seen_at == first_seen
    assert second.last_checked_at == LATER


def test_non_relevant_title_skips_detail(
    session: Session,
    load_fixture: Callable[[str], Any],
) -> None:
    list_payload = _licitaciones_list(
        load_fixture("licitaciones_list.json"),
        title="Servicio de aseo para oficinas",
    )
    detail_called = False

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal detail_called
        if request.url.params.get("estado") == "activas":
            return httpx.Response(200, json=list_payload)
        detail_called = True
        return httpx.Response(200, json=load_fixture("licitaciones_detail.json"))

    budget = RequestBudget(100)
    collector = Collector(
        session,
        licitaciones=_licitaciones_client(handler, budget),
        budget=budget,
    )
    results = collector.run([Source.LICITACION], now=NOW)

    assert results[0].candidates == 0
    assert results[0].relevant == 0
    assert results[0].skipped == 1
    assert detail_called is False
    assert OpportunityRepository(session).count() == 0


def test_dry_run_does_not_persist(
    session: Session,
    load_fixture: Callable[[str], Any],
) -> None:
    list_payload = _licitaciones_list(load_fixture("licitaciones_list.json"))
    detail_payload = load_fixture("licitaciones_detail.json")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.params.get("estado") == "activas":
            return httpx.Response(200, json=list_payload)
        return httpx.Response(200, json=detail_payload)

    budget = RequestBudget(100)
    collector = Collector(
        session,
        licitaciones=_licitaciones_client(handler, budget),
        budget=budget,
    )
    results = collector.run([Source.LICITACION], dry_run=True, now=NOW)

    assert results[0].relevant == 1
    assert OpportunityRepository(session).count() == 0
    assert session.scalar(select(func.count()).select_from(CollectionRunORM)) == 0


def test_quota_error_marks_run_failed(
    session: Session,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"Retry-After": "60"}, json={})

    budget = RequestBudget(100)
    collector = Collector(
        session,
        licitaciones=_licitaciones_client(handler, budget),
        budget=budget,
    )
    results = collector.run([Source.LICITACION], now=NOW)

    assert results[0].status == "failed"
    assert results[0].error is not None
    assert "QuotaExhaustedError" in results[0].error
    assert OpportunityRepository(session).count() == 0
    run = session.scalar(select(CollectionRunORM).order_by(CollectionRunORM.id.desc()))
    assert run is not None
    assert run.status == "failed"


def test_collect_compra_agil_uses_incremental_window(
    session: Session,
    load_fixture: Callable[[str], Any],
) -> None:
    list_payload = load_fixture("compra_agil_list.json")
    list_payload["payload"]["items"] = list_payload["payload"]["items"][:1]
    list_payload["payload"]["paginacion"]["total_paginas"] = 1
    detail_payload = load_fixture("compra_agil_detail.json")
    windows: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v2/compra-agil":
            windows.append(request.url.params["cambio_desde"])
            return httpx.Response(200, json=list_payload)
        return httpx.Response(200, json=detail_payload)

    budget = RequestBudget(100)
    collector = Collector(
        session,
        compra_agil=_compra_agil_client(handler, budget),
        budget=budget,
        lookback_hours=24,
        overlap_minutes=5,
    )
    results = collector.run([Source.COMPRA_AGIL], since=NOW - timedelta(hours=1), now=NOW)

    assert results[0].status == "ok"
    assert results[0].new == 1
    assert results[0].candidates == 1
    stored = OpportunityRepository(session).get(Source.COMPRA_AGIL, "1057539-228-COT26")
    assert stored is not None
    assert stored.budget.amount is not None
    assert stored.work_mode is WorkMode.UNKNOWN
    assert windows == ["2026-12-03T11:00:00Z"]

    second = collector.run([Source.COMPRA_AGIL], now=LATER)
    assert second[0].updated == 1
    assert windows[-1] == "2026-12-03T11:55:00Z"


def test_partial_source_failure_does_not_hide_errors(
    session: Session,
    load_fixture: Callable[[str], Any],
) -> None:
    list_payload = _licitaciones_list(load_fixture("licitaciones_list.json"))

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.params.get("estado") == "activas":
            return httpx.Response(200, json=list_payload)
        return httpx.Response(500, json={})

    budget = RequestBudget(100)
    collector = Collector(
        session,
        licitaciones=_licitaciones_client(handler, budget),
        budget=budget,
    )
    results = collector.run([Source.LICITACION], now=NOW)

    assert results[0].status == "partial"
    assert results[0].error is not None
    assert results[0].relevant == 0
    assert OpportunityRepository(session).count() == 0


def test_evaluation_repository_still_available(session: Session) -> None:
    # Guarda el contrato de Etapa 1: la recolección no crea evaluaciones de viabilidad.
    assert EvaluationRepository(session).count(1) == 0
