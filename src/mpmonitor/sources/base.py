"""Cliente base de fuentes: autenticación, reintentos y cierre."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import Any, ClassVar, Self

from pydantic import SecretStr

from mpmonitor.config import Settings
from mpmonitor.sources.errors import (
    APIConcurrencyError,
    MissingTicketError,
    SourceConnectionError,
    SourceHTTPError,
)
from mpmonitor.sources.http import HttpTransport, QueryParams, RequestBudget, RetryPolicy

logger = logging.getLogger(__name__)

PayloadValidator = Callable[[dict[str, Any]], None]


class BaseSourceClient:
    """Base para clientes de una fuente oficial."""

    source: ClassVar[str]
    base_url: ClassVar[str]

    def __init__(
        self,
        *,
        ticket: str | SecretStr | None,
        transport: HttpTransport | None = None,
        timeout_seconds: float = 20.0,
        user_agent: str = "mercado-publico-monitor/0.2.0",
        min_interval_seconds: float = 1.2,
        retry_policy: RetryPolicy | None = None,
        budget: RequestBudget | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        raw_ticket = ticket.get_secret_value() if isinstance(ticket, SecretStr) else ticket
        if raw_ticket is None or not raw_ticket.strip():
            raise MissingTicketError(
                self.source,
                "Falta el ticket de Mercado Público",
            )
        self._ticket = raw_ticket.strip()
        self._sleep = sleep
        self._retry_policy = retry_policy or RetryPolicy()
        self._owns_transport = transport is None
        self._transport = transport or HttpTransport(
            base_url=self.base_url,
            timeout_seconds=timeout_seconds,
            user_agent=user_agent,
            min_interval_seconds=min_interval_seconds,
            budget=budget,
            sleep=sleep,
        )

    def _get_json(
        self,
        path: str,
        *,
        params: QueryParams | None = None,
        headers: dict[str, str] | None = None,
        validate: PayloadValidator | None = None,
    ) -> dict[str, Any]:
        """GET con reintentos limitados para errores transitorios.

        No reintenta autenticación, cuota agotada, respuestas inválidas ni
        errores HTTP 4xx.
        """

        attempt = 0
        while True:
            try:
                payload = self._transport.get_json(
                    path,
                    source=self.source,
                    params=params,
                    headers=headers,
                )
                if validate is not None:
                    validate(payload)
                return payload
            except (SourceConnectionError, APIConcurrencyError, SourceHTTPError) as exc:
                attempt += 1
                if attempt >= self._retry_policy.max_attempts or not self._retryable(exc):
                    raise
                delay = self._retry_policy.delay_for(attempt - 1)
                logger.warning(
                    "Reintento %s/%s source=%s error=%s delay=%.2fs",
                    attempt,
                    self._retry_policy.max_attempts,
                    self.source,
                    type(exc).__name__,
                    delay,
                )
                self._sleep(delay)

    @staticmethod
    def _retryable(exc: SourceConnectionError | APIConcurrencyError | SourceHTTPError) -> bool:
        if isinstance(exc, (SourceConnectionError, APIConcurrencyError)):
            return True
        return exc.retryable

    @classmethod
    def from_settings(
        cls,
        settings: Settings,
        *,
        transport: HttpTransport | None = None,
        budget: RequestBudget | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> Self:
        return cls(
            ticket=settings.mercado_publico_ticket,
            transport=transport,
            timeout_seconds=settings.http_timeout_seconds,
            user_agent=settings.http_user_agent,
            min_interval_seconds=settings.http_min_interval_seconds,
            retry_policy=RetryPolicy(
                max_attempts=settings.http_max_attempts,
                base_delay_seconds=settings.http_backoff_base_seconds,
                max_delay_seconds=settings.http_backoff_max_seconds,
                jitter_seconds=settings.http_retry_jitter_seconds,
            ),
            budget=budget or RequestBudget(settings.daily_request_budget),
            sleep=sleep,
        )

    def close(self) -> None:
        if self._owns_transport:
            self._transport.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        self.close()
