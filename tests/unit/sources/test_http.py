"""Pruebas del transporte HTTP y de los reintentos."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from mpmonitor.sources.errors import (
    AuthenticationError,
    InvalidResponseError,
    QuotaExhaustedError,
    RequestBudgetExceeded,
    SourceConnectionError,
    SourceHTTPError,
    SourceNotFoundError,
)
from mpmonitor.sources.http import HttpTransport, RequestBudget, RetryPolicy, parse_retry_after
from mpmonitor.sources.licitaciones import LicitacionesClient


def _transport(
    handler: Callable[[httpx.Request], httpx.Response],
    *,
    budget: RequestBudget | None = None,
    sleep: Callable[[float], None] = lambda _: None,
) -> HttpTransport:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return HttpTransport(
        base_url="https://example.test",
        client=client,
        min_interval_seconds=0,
        budget=budget,
        sleep=sleep,
    )


def test_get_json_returns_object_and_user_agent() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["agent"] = request.headers.get("User-Agent")
        return httpx.Response(200, json={"ok": True})

    transport = _transport(handler)
    assert transport.get_json("/resource", source="test") == {"ok": True}
    assert seen["url"] == "https://example.test/resource"
    assert seen["agent"] == "mercado-publico-monitor/0.2.0"


@pytest.mark.parametrize(
    ("status", "error_type"),
    [
        (401, AuthenticationError),
        (403, AuthenticationError),
        (404, SourceNotFoundError),
        (400, SourceHTTPError),
        (503, SourceHTTPError),
    ],
)
def test_http_status_errors(status: int, error_type: type[Exception]) -> None:
    transport = _transport(lambda request: httpx.Response(status, json={}))
    with pytest.raises(error_type):
        transport.get_json("/resource", source="test")


def test_quota_exhausted_includes_retry_after() -> None:
    transport = _transport(
        lambda request: httpx.Response(
            429,
            headers={"Retry-After": "120"},
            json={"error": "quota"},
        )
    )
    with pytest.raises(QuotaExhaustedError) as raised:
        transport.get_json("/resource", source="test")
    assert raised.value.retry_after == 120


def test_invalid_json() -> None:
    transport = _transport(lambda request: httpx.Response(200, text="no es json"))
    with pytest.raises(InvalidResponseError):
        transport.get_json("/resource", source="test")


def test_json_array_is_invalid() -> None:
    transport = _transport(lambda request: httpx.Response(200, json=[1, 2]))
    with pytest.raises(InvalidResponseError):
        transport.get_json("/resource", source="test")


def test_timeout_is_a_connection_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timeout", request=request)

    transport = _transport(handler)
    with pytest.raises(SourceConnectionError):
        transport.get_json("/resource", source="test")


def test_transport_serializes_requests() -> None:
    active = 0
    maximum_active = 0
    guard = threading.Lock()

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal active, maximum_active
        with guard:
            active += 1
            maximum_active = max(maximum_active, active)
        time.sleep(0.02)
        with guard:
            active -= 1
        return httpx.Response(200, json={"ok": True})

    transport = _transport(handler)
    threads = [
        threading.Thread(target=lambda: transport.get_json("/resource", source="test"))
        for _ in range(2)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert maximum_active == 1


def test_connection_error_does_not_leak_url_or_ticket() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom", request=request)

    transport = _transport(handler)
    with pytest.raises(SourceConnectionError) as raised:
        transport.get_json(
            "/resource",
            source="test",
            params={"ticket": "SUPER-SECRET"},
        )
    message = str(raised.value)
    assert "SUPER-SECRET" not in message
    assert "https://example.test" not in message


def test_budget_is_enforced() -> None:
    transport = _transport(
        lambda request: httpx.Response(200, json={}),
        budget=RequestBudget(limit=1),
    )
    assert transport.get_json("/a", source="test") == {}
    with pytest.raises(RequestBudgetExceeded):
        transport.get_json("/b", source="test")


def test_retry_policy_validation() -> None:
    with pytest.raises(ValueError):
        RetryPolicy(max_attempts=0)
    policy = RetryPolicy(max_attempts=3, base_delay_seconds=2, max_delay_seconds=5)
    assert policy.delay_for(0) == 2
    assert policy.delay_for(1) == 4
    assert policy.delay_for(2) == 5


def test_client_retries_http_500_with_backoff(load_fixture: Callable[[str], Any]) -> None:
    calls = 0
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(500, json={"error": "temporal"})
        return httpx.Response(200, json=load_fixture("licitaciones_list.json"))

    transport = _transport(handler, sleep=sleeps.append)
    client = LicitacionesClient(
        ticket="ticket",
        transport=transport,
        retry_policy=RetryPolicy(
            max_attempts=2,
            base_delay_seconds=1,
            max_delay_seconds=1,
        ),
        sleep=sleeps.append,
    )
    listing = client.list_active()
    assert len(listing.items) == 2
    assert calls == 2
    assert sleeps == [1]


def test_client_does_not_retry_authentication(load_fixture: Callable[[str], Any]) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(403, json={})

    transport = _transport(handler)
    client = LicitacionesClient(
        ticket="ticket",
        transport=transport,
        retry_policy=RetryPolicy(max_attempts=5),
    )
    with pytest.raises(AuthenticationError):
        client.list_active()
    assert calls == 1


def test_parse_retry_after() -> None:
    assert parse_retry_after("30") == 30
    assert parse_retry_after("0") == 0
    assert parse_retry_after(None) is None
    assert parse_retry_after("fecha inválida") is None
