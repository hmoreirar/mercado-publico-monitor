"""Pruebas de migraciones Alembic."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, inspect
from sqlalchemy.orm import Session, sessionmaker

from mpmonitor.db.base import Base
from mpmonitor.db.repositories import OpportunityRepository
from mpmonitor.db.session import create_engine_from_url
from mpmonitor.domain.models import Opportunity

ROOT = Path(__file__).resolve().parents[2]


def _alembic_config(database_path: Path) -> Config:
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "alembic"))
    config.set_main_option("sqlalchemy.url", f"sqlite:///{database_path}")
    return config


def _session(engine: Engine) -> Session:
    return sessionmaker(bind=engine, expire_on_commit=False)()


def test_upgrade_from_empty_database(tmp_path: Path) -> None:
    database_path = tmp_path / "empty.db"
    command.upgrade(_alembic_config(database_path), "head")

    engine = create_engine_from_url(f"sqlite:///{database_path}")
    inspector = inspect(engine)
    tables = set(inspector.get_table_names()) - {"alembic_version"}

    assert tables == {
        "api_usage",
        "collection_runs",
        "evaluations",
        "notifications",
        "opportunities",
        "opportunity_categories",
    }
    unique = inspector.get_unique_constraints("opportunities")
    assert any(constraint["column_names"] == ["source", "external_id"] for constraint in unique)
    columns = {column["name"] for column in inspector.get_columns("opportunities")}
    assert {"work_mode", "relevance_score"} <= columns
    engine.dispose()


def test_upgrade_from_previous_revision_preserves_existing_rows(tmp_path: Path) -> None:
    database_path = tmp_path / "stage2.db"
    config = _alembic_config(database_path)
    command.upgrade(config, "0001_initial")

    connection = sqlite3.connect(database_path)
    connection.execute(
        """
        INSERT INTO opportunities (
            source, external_id, title, buyer_name, modality, status,
            source_status, budget_currency, budget_is_published, is_active,
            first_seen_at, last_checked_at, content_hash, raw_data,
            created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "licitacion",
            "1234-5-LE26",
            "Oportunidad existente",
            "Organismo",
            "LE",
            "publicada",
            "5",
            "CLP",
            0,
            1,
            "2026-12-01T12:00:00+00:00",
            "2026-12-01T12:00:00+00:00",
            "x" * 64,
            "{}",
            "2026-12-01T12:00:00+00:00",
            "2026-12-01T12:00:00+00:00",
        ),
    )
    connection.commit()
    connection.close()

    command.upgrade(config, "head")

    connection = sqlite3.connect(database_path)
    row = connection.execute(
        "SELECT title, work_mode, relevance_score FROM opportunities"
    ).fetchone()
    connection.close()
    assert row == ("Oportunidad existente", "desconocido", 0)


def test_upgrade_existing_database_is_idempotent(
    tmp_path: Path,
    make_opportunity: Callable[..., Opportunity],
) -> None:
    database_path = tmp_path / "existing.db"
    config = _alembic_config(database_path)
    command.upgrade(config, "head")

    engine = create_engine_from_url(f"sqlite:///{database_path}")
    with _session(engine) as session:
        repository = OpportunityRepository(session)
        repository.upsert(make_opportunity())
        session.commit()

    command.upgrade(config, "head")

    with _session(engine) as session:
        repository = OpportunityRepository(session)
        assert repository.count() == 1
        stored = repository.get(make_opportunity().source, make_opportunity().external_id)
        assert stored is not None
        assert stored.title == make_opportunity().title

    engine.dispose()


def test_downgrade_and_upgrade(tmp_path: Path) -> None:
    database_path = tmp_path / "roundtrip.db"
    config = _alembic_config(database_path)
    command.upgrade(config, "head")
    command.downgrade(config, "base")

    engine = create_engine_from_url(f"sqlite:///{database_path}")
    assert "opportunities" not in inspect(engine).get_table_names()
    engine.dispose()

    command.upgrade(config, "head")
    engine = create_engine_from_url(f"sqlite:///{database_path}")
    assert "opportunities" in inspect(engine).get_table_names()
    engine.dispose()


def test_migration_schema_matches_orm_metadata(tmp_path: Path) -> None:
    migrated_path = tmp_path / "migrated.db"
    command.upgrade(_alembic_config(migrated_path), "head")
    migrated_engine = create_engine_from_url(f"sqlite:///{migrated_path}")

    orm_path = tmp_path / "orm.db"
    orm_engine = create_engine_from_url(f"sqlite:///{orm_path}")
    Base.metadata.create_all(orm_engine)

    migrated_inspector = inspect(migrated_engine)
    orm_inspector = inspect(orm_engine)
    migrated_tables = set(migrated_inspector.get_table_names()) - {"alembic_version"}
    orm_tables = set(orm_inspector.get_table_names())

    assert migrated_tables == orm_tables
    for table in sorted(migrated_tables):
        migrated_columns = {
            (column["name"], str(column["type"]), column["nullable"])
            for column in migrated_inspector.get_columns(table)
        }
        orm_columns = {
            (column["name"], str(column["type"]), column["nullable"])
            for column in orm_inspector.get_columns(table)
        }
        assert migrated_columns == orm_columns, table

    migrated_engine.dispose()
    orm_engine.dispose()
