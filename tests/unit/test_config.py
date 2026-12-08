"""Pruebas de configuración externa."""

from __future__ import annotations

from decimal import Decimal

import pytest
from pydantic import ValidationError

from mpmonitor.config import Settings


def test_settings_defaults() -> None:
    settings = Settings(_env_file=None)
    assert settings.database_url == "sqlite:///./data/mpmonitor.db"
    assert settings.timezone == "America/Santiago"
    assert settings.http_user_agent == "mercado-publico-monitor/0.3.0"
    assert settings.http_max_attempts == 3
    assert settings.relevance_min_score == 5
    assert settings.compra_agil_lookback_hours == 24
    assert settings.collection_overlap_minutes == 5
    assert settings.viability_high_max_budget_clp == Decimal("30000000")
    assert settings.deadline_alert_hours_list == (48, 24)
    assert settings.licitaciones_detail_strategy == "keyword"
    assert settings.mercado_publico_ticket is None


def test_settings_reads_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "sqlite:///./tmp/test.db")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:secreto")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "-100123")
    monkeypatch.setenv("MERCADO_PUBLICO_TICKET", "ticket-secreto")

    settings = Settings(_env_file=None)

    assert settings.database_url == "sqlite:///./tmp/test.db"
    assert settings.telegram_chat_id == "-100123"
    assert settings.telegram_bot_token is not None
    assert settings.telegram_bot_token.get_secret_value() == "123456:secreto"
    assert settings.mercado_publico_ticket is not None
    assert "secreto" not in repr(settings)


def test_settings_treats_empty_secrets_as_none(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "  ")
    monkeypatch.setenv("MERCADO_PUBLICO_TICKET", "")

    settings = Settings(_env_file=None)

    assert settings.telegram_bot_token is None
    assert settings.telegram_chat_id is None
    assert settings.mercado_publico_ticket is None


def test_settings_rejects_non_sqlite_database() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, database_url="postgresql://localhost/db")


def test_settings_rejects_invalid_timezone() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, timezone="Marte/Olympus")


def test_settings_rejects_invalid_maule_region() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, maule_region_code=99)


def test_settings_validates_deadline_hours() -> None:
    settings = Settings(_env_file=None, deadline_alert_hours="24, 48")
    assert settings.deadline_alert_hours_list == (48, 24)

    invalid = Settings(_env_file=None, deadline_alert_hours="0,24")
    with pytest.raises(ValueError):
        _ = invalid.deadline_alert_hours_list
