"""Central logger.

Writes to both stderr (so it shows in the terminal / .run/backend.log when
started via start_app.sh) and a rotating file at `settings.log_file`, so errors
like Gmail quota failures can be retrieved later regardless of how the backend
was launched.
"""
from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler

from .config import settings

_LOGGER_NAME = "inbox_cleaner"


def _configure() -> logging.Logger:
    log = logging.getLogger(_LOGGER_NAME)
    if getattr(log, "_configured", False):
        return log

    log.setLevel(getattr(logging, settings.log_level.upper(), logging.INFO))
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")

    settings.log_file.parent.mkdir(parents=True, exist_ok=True)
    file_handler = RotatingFileHandler(
        settings.log_file, maxBytes=1_000_000, backupCount=3, encoding="utf-8"
    )
    file_handler.setFormatter(fmt)

    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(fmt)

    log.addHandler(file_handler)
    log.addHandler(stream_handler)
    log.propagate = False
    log._configured = True  # type: ignore[attr-defined]
    return log


logger = _configure()
