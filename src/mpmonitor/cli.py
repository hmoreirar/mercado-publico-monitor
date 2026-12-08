"""CLI de configuración, migraciones y recolección manual."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from datetime import UTC, datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect

from mpmonitor import __version__
from mpmonitor.config import Settings, get_settings
from mpmonitor.db.session import (
    create_engine_from_url,
    create_session_factory,
    ensure_sqlite_parent,
    session_scope,
)
from mpmonitor.domain.enums import Source
from mpmonitor.logging import configure_logging
from mpmonitor.services.collector import Collector, SourceCollectionResult
from mpmonitor.services.relevance import RelevanceFilter
from mpmonitor.sources import CompraAgilClient, LicitacionesClient
from mpmonitor.sources.errors import SourceError
from mpmonitor.sources.http import RequestBudget


def _positive_int(value: str) -> int:
    parsed = int(value)
    if parsed < 1:
        raise argparse.ArgumentTypeError("debe ser un entero positivo")
    return parsed


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="mpmonitor", description="Monitor de Mercado Público")
    parser.add_argument("--version", action="version", version=f"mpmonitor {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("config-check", help="Valida la configuración externa")
    subparsers.add_parser("init-db", help="Aplica las migraciones Alembic hasta head")

    collect = subparsers.add_parser("collect", help="Recolecta y persiste oportunidades")
    collect.add_argument(
        "--source",
        choices=("all", "licitaciones", "compra_agil"),
        default="all",
        help="Fuente a recolectar",
    )
    collect.add_argument(
        "--full",
        action="store_true",
        help="Consulta el detalle de todas las licitaciones activas",
    )
    collect.add_argument(
        "--since",
        help="Inicio ISO-8601 para Compra Ágil. Sin valor usa la última ejecución",
    )
    collect.add_argument("--dry-run", action="store_true", help="No persiste cambios")
    collect.add_argument("--max-pages", type=_positive_int, help="Máximo de páginas de Compra Ágil")
    collect.add_argument("--limit", type=_positive_int, help="Máximo de detalles por fuente")
    return parser


def _config_check(settings: Settings) -> int:
    ensure_sqlite_parent(settings.database_url)
    alert_hours = settings.deadline_alert_hours_list
    print("Configuración válida")
    print(f"database_url: {settings.database_url}")
    print(f"timezone: {settings.timezone}")
    print(f"licitaciones_detail_strategy: {settings.licitaciones_detail_strategy}")
    print(f"relevance_min_score: {settings.relevance_min_score}")
    print(f"compra_agil_lookback_hours: {settings.compra_agil_lookback_hours}")
    print(f"collection_overlap_minutes: {settings.collection_overlap_minutes}")
    print(f"deadline_alert_hours: {','.join(str(hour) for hour in alert_hours)}")
    print(f"mercado_publico_ticket_configurado: {settings.mercado_publico_ticket is not None}")
    print(
        f"telegram_configurado: {bool(settings.telegram_bot_token and settings.telegram_chat_id)}"
    )
    return 0


def _alembic_config(settings: Settings) -> Config:
    config_path = Path.cwd() / "alembic.ini"
    if not config_path.is_file():
        raise FileNotFoundError(
            f"No se encontró {config_path}. Ejecuta el comando desde la raíz del proyecto."
        )
    config = Config(str(config_path))
    config.set_main_option("sqlalchemy.url", settings.database_url)
    return config


def _parse_since(value: str, settings: Settings) -> datetime:
    try:
        if len(value) == 10:
            day = datetime.fromisoformat(value).date()
            parsed = datetime.combine(day, time.min)
        else:
            parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"--since inválido: {value!r}") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=ZoneInfo(settings.timezone))
    return parsed.astimezone(UTC)


def _print_result(result: SourceCollectionResult) -> None:
    print(
        f"source={result.source.value} status={result.status} "
        f"fetched={result.fetched} candidates={result.candidates} "
        f"relevant={result.relevant} new={result.new} updated={result.updated} "
        f"skipped={result.skipped} requests={result.requests}"
    )
    if result.error:
        print(f"error: {result.error}", file=sys.stderr)


def _collect(args: argparse.Namespace, settings: Settings) -> int:
    engine = create_engine_from_url(settings.database_url)
    inspector = inspect(engine)
    if not inspector.has_table("opportunities"):
        print(
            "La base de datos no está inicializada. Ejecuta: uv run alembic upgrade head",
            file=sys.stderr,
        )
        engine.dispose()
        return 1
    columns = {column["name"] for column in inspector.get_columns("opportunities")}
    if not {"work_mode", "relevance_score"} <= columns:
        print(
            "La base de datos no tiene las columnas de Etapa 3. "
            "Ejecuta: uv run alembic upgrade head",
            file=sys.stderr,
        )
        engine.dispose()
        return 1

    if args.source == "all":
        sources: tuple[Source, ...] = (Source.LICITACION, Source.COMPRA_AGIL)
    else:
        source_map = {
            "licitaciones": Source.LICITACION,
            "compra_agil": Source.COMPRA_AGIL,
        }
        sources = (source_map[args.source],)

    try:
        since = _parse_since(args.since, settings) if args.since else None
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        engine.dispose()
        return 1

    budget = RequestBudget(settings.daily_request_budget)
    licitaciones: LicitacionesClient | None = None
    compra_agil: CompraAgilClient | None = None
    try:
        if Source.LICITACION in sources:
            licitaciones = LicitacionesClient.from_settings(settings, budget=budget)
        if Source.COMPRA_AGIL in sources:
            compra_agil = CompraAgilClient.from_settings(settings, budget=budget)
    except (SourceError, ValueError) as exc:
        if licitaciones is not None:
            licitaciones.close()
        if compra_agil is not None:
            compra_agil.close()
        print(f"No se pudo inicializar la fuente: {exc}", file=sys.stderr)
        engine.dispose()
        return 1

    factory = create_session_factory(engine)
    try:
        with session_scope(factory) as session:
            collector = Collector(
                session,
                licitaciones=licitaciones,
                compra_agil=compra_agil,
                relevance=RelevanceFilter(
                    min_score=settings.relevance_min_score,
                    maule_region_code=settings.maule_region_code,
                ),
                budget=budget,
                lookback_hours=settings.compra_agil_lookback_hours,
                overlap_minutes=settings.collection_overlap_minutes,
            )
            results = collector.run(
                sources,
                full=args.full or settings.licitaciones_detail_strategy == "full",
                since=since,
                dry_run=args.dry_run,
                max_pages=args.max_pages,
                limit=args.limit,
            )
    finally:
        if licitaciones is not None:
            licitaciones.close()
        if compra_agil is not None:
            compra_agil.close()
        engine.dispose()

    if args.dry_run:
        print("dry-run: no se persistieron oportunidades")
    for result in results:
        _print_result(result)
    return 1 if any(result.status != "ok" for result in results) else 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    settings = get_settings()
    configure_logging(settings)

    if args.command == "config-check":
        return _config_check(settings)
    if args.command == "init-db":
        command.upgrade(_alembic_config(settings), "head")
        print("Base de datos migrada a head")
        return 0
    if args.command == "collect":
        try:
            return _collect(args, settings)
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 1

    parser.error(f"Comando desconocido: {args.command}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
