"""Fixtures compartidas de pruebas."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from mpmonitor.db.base import Base
from mpmonitor.db.session import create_engine_from_url, create_session_factory
from mpmonitor.domain.enums import OpportunityStatus, Source
from mpmonitor.domain.models import Budget, Buyer, Opportunity

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)
FIXTURES = Path(__file__).resolve().parent / "fixtures"


@pytest.fixture
def load_fixture() -> Callable[[str], Any]:
    def _load(name: str) -> Any:
        return json.loads((FIXTURES / name).read_text(encoding="utf-8"))

    return _load


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Engine]:
    database_url = f"sqlite:///{tmp_path / 'test.db'}"
    engine = create_engine_from_url(database_url)
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def session(engine: Engine) -> Iterator[Session]:
    factory = create_session_factory(engine)
    with factory() as session:
        yield session
        session.rollback()


@pytest.fixture
def make_opportunity() -> Callable[..., Opportunity]:
    def _make(**overrides: object) -> Opportunity:
        values: dict[str, Any] = {
            "source": Source.LICITACION,
            "external_id": "1000-27-LP26",
            "title": "Desarrollo de plataforma web de gestión documental",
            "description": "Servicio de desarrollo de software a medida",
            "buyer": Buyer(
                code="7248",
                name="Municipalidad de Talca",
                rut="69.123.456-7",
                region_code=7,
                region_name="Región del Maule",
                commune="Talca",
            ),
            "modality": "LE",
            "status": OpportunityStatus.PUBLISHED,
            "source_status": "5",
            "published_at": datetime(2026, 12, 1, 9, 0, tzinfo=UTC),
            "closes_at": datetime(2026, 12, 10, 15, 0, tzinfo=UTC),
            "budget": Budget(amount=Decimal("25000000"), currency="CLP", is_published=True),
            "official_url": "https://www.mercadopublico.cl/ficha/1000-27-LP26",
            "first_seen_at": NOW,
            "last_checked_at": NOW,
            "raw_data": {"origen": "test"},
        }
        values.update(overrides)
        return Opportunity(**values)

    return _make
