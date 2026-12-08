"""Errores tipados de las fuentes externas."""

from __future__ import annotations


class SourceError(Exception):
    """Error base de una fuente externa.

    Los mensajes nunca incluyen tickets, tokens ni URLs con query string.
    """

    def __init__(self, source: str, message: str) -> None:
        self.source = source
        self.message = message
        super().__init__(f"[{source}] {message}")


class MissingTicketError(SourceError):
    """No se configuró el ticket de acceso."""


class AuthenticationError(SourceError):
    """Ticket ausente, inválido, inactivo o sin permisos."""


class QuotaExhaustedError(SourceError):
    """La API agotó la cuota diaria."""

    def __init__(self, source: str, message: str, *, retry_after: float | None = None) -> None:
        self.retry_after = retry_after
        super().__init__(source, message)


class SourceHTTPError(SourceError):
    """Respuesta HTTP no exitosa."""

    def __init__(
        self,
        source: str,
        message: str,
        *,
        status_code: int,
        retry_after: float | None = None,
    ) -> None:
        self.status_code = status_code
        self.retry_after = retry_after
        super().__init__(source, message)

    @property
    def retryable(self) -> bool:
        return self.status_code >= 500 or self.status_code in {408, 425}


class SourceNotFoundError(SourceHTTPError):
    """El recurso solicitado no existe."""


class SourceConnectionError(SourceError):
    """Timeout o fallo de conexión."""

    def __init__(self, source: str, message: str, *, reason: str | None = None) -> None:
        self.reason = reason
        super().__init__(source, message)


class InvalidResponseError(SourceError):
    """JSON inválido o estructura inesperada."""


class APIConcurrencyError(SourceError):
    """La API detectó solicitudes simultáneas."""


class SourceAPIError(SourceError):
    """Error de negocio informado por el cuerpo de la API."""

    def __init__(self, source: str, message: str, *, code: str) -> None:
        self.code = code
        super().__init__(source, message)


class RequestBudgetExceeded(SourceError):
    """Se alcanzó el tope local de solicitudes antes de llamar a la API."""


class NormalizationError(SourceError):
    """Un dato válido a nivel HTTP no se puede convertir al dominio."""
