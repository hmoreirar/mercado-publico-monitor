"""Conversión de fechas de las APIs a UTC."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from mpmonitor.sources.errors import InvalidResponseError

SANTIAGO = ZoneInfo("America/Santiago")

_FRACTION = re.compile(r"(\.\d{6})\d+")
_TRAILING_Z = re.compile(r"Z$", re.IGNORECASE)


def _with_santiago_if_naive(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=SANTIAGO)
    return value


def parse_source_datetime(
    value: str | None,
    *,
    source: str,
    field: str,
) -> datetime | None:
    """Parsea una fecha ISO-8601 de la API y la entrega en UTC.

    Una fecha sin offset se interpreta como ``America/Santiago``. No se asigna
    UTC directamente.
    """

    if value is None:
        return None
    text = value.strip()
    if not text:
        return None
    text = _TRAILING_Z.sub("+00:00", text)
    text = _FRACTION.sub(r"\1", text)
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise InvalidResponseError(
            source,
            f"Fecha inválida en {field}: {value!r}",
        ) from exc
    return _with_santiago_if_naive(parsed).astimezone(UTC)


def format_api_datetime(value: datetime, *, source: str) -> str:
    """Formatea un datetime como ISO-8601 UTC con ``Z``."""

    if not isinstance(value, datetime):
        raise TypeError(f"Se esperaba datetime, se recibió {type(value)!r}")
    if value.tzinfo is None:
        value = value.replace(tzinfo=SANTIAGO)
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def format_date_ddmmaaaa(value: date) -> str:
    if not isinstance(value, date):
        raise TypeError(f"Se esperaba date, se recibió {type(value)!r}")
    return value.strftime("%d%m%Y")


def ensure_observed_at(value: datetime, *, source: str) -> datetime:
    """Normaliza el instante de observación a UTC."""

    if not isinstance(value, datetime):
        raise TypeError(f"Se esperaba datetime, se recibió {type(value)!r}")
    return _with_santiago_if_naive(value).astimezone(UTC)
