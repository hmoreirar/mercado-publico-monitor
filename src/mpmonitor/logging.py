"""Configuración de logging para CLI y futuros servicios."""

from __future__ import annotations

import logging

from mpmonitor.config import Settings

LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s %(message)s"


def configure_logging(settings: Settings) -> None:
    """Configura logging básico sin exponer secretos."""

    logging.basicConfig(
        level=getattr(logging, settings.log_level),
        format=LOG_FORMAT,
        force=True,
    )
