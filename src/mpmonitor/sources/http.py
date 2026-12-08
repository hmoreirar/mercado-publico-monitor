"""Transporte HTTP síncrono, sin concurrencia y con errores tipados."""

from __future__ import annotations

import logging
import random
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import urlsplit

import httpx

from mpmonitor.sources.errors import (
    AuthenticationError,
    InvalidResponseError,
    QuotaExhaustedError,
    RequestBudgetExceeded,
    SourceConnectionError,
    SourceHTTPError,
    SourceNotFoundError,
)

logger = logging.getLogger(__name__)

QueryValue = str | int | float | bool | None
QueryParams = (
    Mapping[str, QueryValue | Sequence[QueryValue]]
    | list[tuple[str, QueryValue]]
    | tuple[tuple[str, QueryValue], ...]
)


def safe_path(url: str) -> str:
    """Ruta sin query string, para mensajes de error y logs."""

    path = urlsplit(url).path
    return path or "/"


def parse_retry_after(value: str | None) -> float | None:
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        parsed = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return max(0.0, (parsed - datetime.now(UTC)).total_seconds())


@dataclass
class RequestBudget:
    """Tope local de solicitudes por proceso.

    Cada intento HTTP, incluidos los reintentos, consume una unidad. La cuota
    diaria real la informa la API; este tope evita agotarla por errores propios.
    """

    limit: int
    used: int = 0
    used_by_source: dict[str, int] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.limit <= 0:
            raise ValueError("El límite de solicitudes debe ser positivo")

    def consume(self, source: str) -> None:
        if self.used >= self.limit:
            raise RequestBudgetExceeded(
                source,
                f"Tope local de {self.limit} solicitudes alcanzado",
            )
        self.used += 1
        self.used_by_source[source] = self.used_by_source.get(source, 0) + 1

    def used_for(self, source: str) -> int:
        return self.used_by_source.get(source, 0)

    @property
    def remaining(self) -> int:
        return max(0, self.limit - self.used)


@dataclass(frozen=True)
class RetryPolicy:
    """Política de reintentos con backoff exponencial y jitter opcional."""

    max_attempts: int = 3
    base_delay_seconds: float = 1.0
    max_delay_seconds: float = 30.0
    jitter_seconds: float = 0.0

    def __post_init__(self) -> None:
        if self.max_attempts < 1:
            raise ValueError("max_attempts debe ser al menos 1")
        if self.base_delay_seconds < 0 or self.max_delay_seconds < 0:
            raise ValueError("Los delays no pueden ser negativos")
        if self.jitter_seconds < 0:
            raise ValueError("jitter_seconds no puede ser negativo")

    def delay_for(self, attempt: int) -> float:
        delay = min(
            self.max_delay_seconds,
            self.base_delay_seconds * (2**attempt),
        )
        if self.jitter_seconds:
            delay += random.uniform(0, self.jitter_seconds)
        return delay


class HttpTransport:
    """Cliente HTTP de bajo nivel.

    - Una sola solicitud a la vez mediante lock.
    - Espaciado mínimo entre solicitudes.
    - Presupuesto local de solicitudes.
    - Sin reintentos: la política vive en los clientes de fuente.
    """

    def __init__(
        self,
        *,
        base_url: str = "",
        timeout_seconds: float = 20.0,
        user_agent: str = "mercado-publico-monitor/0.3.0",
        min_interval_seconds: float = 1.2,
        budget: RequestBudget | None = None,
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds debe ser positivo")
        if min_interval_seconds < 0:
            raise ValueError("min_interval_seconds no puede ser negativo")
        self._base_url = base_url.rstrip("/")
        self._user_agent = user_agent
        self._min_interval_seconds = min_interval_seconds
        self._budget = budget
        self._sleep = sleep
        self._clock = clock
        self._last_request_at: float | None = None
        self._lock = threading.Lock()
        self._owns_client = client is None
        self._client = client or httpx.Client(
            timeout=httpx.Timeout(timeout_seconds),
            follow_redirects=True,
        )

    def _full_url(self, path: str) -> str:
        if path.startswith(("http://", "https://")):
            return path
        return f"{self._base_url}/{path.lstrip('/')}"

    def _wait_for_slot(self) -> None:
        if self._min_interval_seconds <= 0:
            return
        now = self._clock()
        if self._last_request_at is not None:
            wait = self._min_interval_seconds - (now - self._last_request_at)
            if wait > 0:
                self._sleep(wait)
        self._last_request_at = self._clock()

    def _headers(self, headers: Mapping[str, str] | None) -> dict[str, str]:
        merged = {"User-Agent": self._user_agent, "Accept": "application/json"}
        if headers:
            merged.update(headers)
        return merged

    def get_json(
        self,
        path: str,
        *,
        source: str,
        params: QueryParams | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> dict[str, Any]:
        """Realiza una solicitud GET y devuelve un objeto JSON.

        Los errores HTTP se traducen a excepciones tipadas. El cliente de fuente
        decide si corresponde reintentar.
        """

        url = self._full_url(path)
        display_path = safe_path(url)
        with self._lock:
            self._wait_for_slot()
            if self._budget is not None:
                self._budget.consume(source)
            logger.debug("GET %s source=%s", display_path, source)
            try:
                response = self._client.get(
                    url,
                    params=params,
                    headers=self._headers(headers),
                )
            except httpx.TimeoutException as exc:
                raise SourceConnectionError(
                    source,
                    f"Timeout al consultar {display_path}",
                    reason=type(exc).__name__,
                ) from exc
            except httpx.RequestError as exc:
                raise SourceConnectionError(
                    source,
                    f"Error de conexión al consultar {display_path}",
                    reason=type(exc).__name__,
                ) from exc

            self._raise_for_status(response, source, display_path)
            try:
                payload = response.json()
            except ValueError as exc:
                raise InvalidResponseError(
                    source,
                    f"Respuesta JSON inválida en {display_path}",
                ) from exc
            if not isinstance(payload, dict):
                raise InvalidResponseError(
                    source,
                    f"La respuesta de {display_path} no es un objeto JSON",
                )
            return payload

    def _raise_for_status(
        self,
        response: httpx.Response,
        source: str,
        display_path: str,
    ) -> None:
        status = response.status_code
        if 200 <= status < 300:
            return
        retry_after = parse_retry_after(response.headers.get("Retry-After"))
        if status in {401, 403}:
            raise AuthenticationError(
                source,
                f"Autenticación rechazada (HTTP {status}) en {display_path}",
            )
        if status == 404:
            raise SourceNotFoundError(
                source,
                f"Recurso no encontrado (HTTP 404) en {display_path}",
                status_code=status,
            )
        if status == 429:
            raise QuotaExhaustedError(
                source,
                f"Cuota agotada (HTTP 429) en {display_path}",
                retry_after=retry_after,
            )
        raise SourceHTTPError(
            source,
            f"HTTP {status} en {display_path}",
            status_code=status,
            retry_after=retry_after,
        )

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> HttpTransport:
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        self.close()
