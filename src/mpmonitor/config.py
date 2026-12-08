"""Configuración externa validada con pydantic-settings."""

from __future__ import annotations

from decimal import Decimal
from functools import lru_cache
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from mpmonitor.domain.regions import Region


class Settings(BaseSettings):
    """Configuración de la aplicación.

    Los nombres de las variables de entorno se derivan del nombre del campo en
    mayúsculas. Los secretos son opcionales para permitir tareas locales sin
    credenciales.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    database_url: str = "sqlite:///./data/mpmonitor.db"
    timezone: str = "America/Santiago"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"

    mercado_publico_ticket: SecretStr | None = None
    telegram_bot_token: SecretStr | None = None
    telegram_chat_id: str | None = None

    http_timeout_seconds: float = Field(default=20.0, gt=0)
    http_min_interval_seconds: float = Field(default=1.2, ge=0)
    http_user_agent: str = Field(default="mercado-publico-monitor/0.3.0", min_length=1)
    http_max_attempts: int = Field(default=3, ge=1, le=10)
    http_backoff_base_seconds: float = Field(default=1.0, ge=0)
    http_backoff_max_seconds: float = Field(default=30.0, ge=0)
    http_retry_jitter_seconds: float = Field(default=0.5, ge=0)
    daily_request_budget: int = Field(default=8000, gt=0)

    relevance_min_score: int = Field(default=5, ge=1, le=100)
    compra_agil_lookback_hours: int = Field(default=24, ge=1)
    collection_overlap_minutes: int = Field(default=5, ge=0)

    maule_region_code: int = 7
    viability_high_max_budget_clp: Decimal = Field(default=Decimal("30000000"), gt=0)
    viability_low_min_budget_clp: Decimal = Field(default=Decimal("100000000"), gt=0)
    deadline_alert_hours: str = "48,24"
    licitaciones_detail_strategy: Literal["keyword", "full"] = "keyword"

    @field_validator("mercado_publico_ticket", "telegram_bot_token", mode="before")
    @classmethod
    def empty_secret_to_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("telegram_chat_id", mode="before")
    @classmethod
    def empty_chat_id_to_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("database_url")
    @classmethod
    def validate_database_url(cls, value: str) -> str:
        if not value.startswith("sqlite"):
            raise ValueError("La Etapa 1 solo admite bases SQLite")
        if value == "sqlite://":
            raise ValueError("DATABASE_URL debe incluir una ruta de archivo")
        return value

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except ZoneInfoNotFoundError as exc:
            raise ValueError(f"Zona horaria desconocida: {value}") from exc
        return value

    @field_validator("maule_region_code")
    @classmethod
    def validate_maule_region(cls, value: int) -> int:
        if Region.from_code(value) is None:
            raise ValueError(f"Código de región inválido: {value}")
        return value

    @property
    def deadline_alert_hours_list(self) -> tuple[int, ...]:
        """Ventanas de alerta ordenadas de mayor a menor."""

        parts = [part.strip() for part in self.deadline_alert_hours.split(",") if part.strip()]
        try:
            hours = tuple(sorted((int(part) for part in parts), reverse=True))
        except ValueError as exc:
            raise ValueError(
                "DEADLINE_ALERT_HOURS debe contener enteros separados por coma"
            ) from exc
        if not hours or any(hour <= 0 for hour in hours):
            raise ValueError("DEADLINE_ALERT_HOURS debe contener horas positivas")
        return hours


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Devuelve la configuración cargada una sola vez por proceso."""

    return Settings()
