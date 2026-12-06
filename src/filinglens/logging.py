"""Structured logging with a per-request id."""

import logging
import sys
import uuid

import structlog
from structlog.contextvars import bind_contextvars, clear_contextvars


def configure_logging(level: str = "INFO", json_output: bool = True) -> None:
    """Configure structlog. JSON lines on stdout, or a console format for local work."""
    numeric_level = logging.getLevelNamesMapping()[level.upper()]
    renderer = (
        structlog.processors.JSONRenderer() if json_output else structlog.dev.ConsoleRenderer()
    )
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.format_exc_info,
            renderer,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(numeric_level),
        logger_factory=structlog.PrintLoggerFactory(file=sys.stdout),
        cache_logger_on_first_use=False,
    )


def get_logger(name: str | None = None) -> structlog.typing.FilteringBoundLogger:
    logger: structlog.typing.FilteringBoundLogger = structlog.get_logger(name)
    return logger


def bind_request_id(request_id: str | None = None) -> str:
    """Attach a request id to every log line of the current context; returns it."""
    request_id = request_id or uuid.uuid4().hex[:12]
    bind_contextvars(request_id=request_id)
    return request_id


def clear_request_id() -> None:
    clear_contextvars()
