"""Configuración de logging para CLI y futuros servicios."""

from __future__ import annotations

import logging

from mpmonitor.config import Settings

LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s %(message)s"


def configure_logging(settings: Settings) -> None:
    """Configura logging básico sin exponer secretos.

    httpx registra la URL completa de cada solicitud, incluido el ticket de
    Licitaciones en el query string. Esos loggers se silencian para evitar
    filtrar credenciales.
    """

    logging.basicConfig(
        level=getattr(logging, settings.log_level),
        format=LOG_FORMAT,
        force=True,
    )
    for noisy_logger in ("httpx", "httpcore", "httpcore.connection", "httpcore.http11"):
        logging.getLogger(noisy_logger).setLevel(logging.WARNING)
