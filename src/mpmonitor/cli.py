"""CLI mínima de la Etapa 1."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from alembic import command
from alembic.config import Config

from mpmonitor import __version__
from mpmonitor.config import Settings, get_settings
from mpmonitor.db.session import ensure_sqlite_parent
from mpmonitor.logging import configure_logging


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="mpmonitor", description="Monitor de Mercado Público")
    parser.add_argument("--version", action="version", version=f"mpmonitor {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("config-check", help="Valida la configuración externa")
    subparsers.add_parser("init-db", help="Aplica las migraciones Alembic hasta head")
    return parser


def _config_check(settings: Settings) -> int:
    ensure_sqlite_parent(settings.database_url)
    alert_hours = settings.deadline_alert_hours_list
    print("Configuración válida")
    print(f"database_url: {settings.database_url}")
    print(f"timezone: {settings.timezone}")
    print(f"licitaciones_detail_strategy: {settings.licitaciones_detail_strategy}")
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

    parser.error(f"Comando desconocido: {args.command}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
