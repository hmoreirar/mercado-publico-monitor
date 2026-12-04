"""Tipos SQLAlchemy personalizados."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import String
from sqlalchemy.engine import Dialect
from sqlalchemy.types import TypeDecorator


class UTCDateTime(TypeDecorator[datetime]):
    """Guarda datetimes conscientes como ISO-8601 UTC en SQLite.

    SQLite no conserva la zona horaria en su tipo DATETIME nativo. Almacenar el
    texto ISO-8601 completo evita perder el offset y permite comparar fechas
    lexicográficamente porque todas se normalizan a UTC.
    """

    impl = String(32)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> str | None:
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("UTCDateTime requiere un datetime con zona horaria")
        return value.astimezone(UTC).isoformat(timespec="microseconds")

    def process_result_value(self, value: Any, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        if not isinstance(value, str):
            raise TypeError(f"Se esperaba texto ISO-8601, se recibió {type(value)!r}")
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed.astimezone(UTC)
