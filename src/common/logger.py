# Copyright (c) 2010-2025 Evolveum and contributors
#
# Licensed under the EUPL-1.2 or later.

import logging
import re
import sys
from contextvars import ContextVar

from colorlog import ColoredFormatter

from src.config import config

request_id: ContextVar[str] = ContextVar("request_id", default="-")

REDACTED = "[REDACTED]"

_AUTH_HEADER_VALUE = re.compile(r"\b(?P<scheme>bearer|basic)\s+[\w.~+/=-]+", re.IGNORECASE)

_SENSITIVE_KEY_VALUE = re.compile(
    r"\b(?P<key>[\w-]*(?:auth|cookie|key|secret|token|passw)[\w-]*)"
    r"(?P<separator>['\"]?\s*[:=]\s*['\"]?)"
    r"[^\s,;'\"]+",
    re.IGNORECASE,
)

_PROVIDER_API_KEY = re.compile(r"\b(?:sk|pk)-[\w*-]{8,}")

_EMAIL = re.compile(r"\b[\w.%+-]+@[\w-]+(?:\.[\w-]+)*\.[A-Za-z]{2,}\b")

_APP_LOGGER_NAME = __name__.partition(".")[0]


def redact(text: str) -> str:
    """
    Mask credentials and known PII (e.g. e-mail addresses) in a log text.
    """
    text = _AUTH_HEADER_VALUE.sub(rf"\g<scheme> {REDACTED}", text)
    text = _SENSITIVE_KEY_VALUE.sub(rf"\g<key>\g<separator>{REDACTED}", text)
    text = _PROVIDER_API_KEY.sub(REDACTED, text)
    text = _EMAIL.sub(REDACTED, text)
    return text


class RequestContextFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id.get()
        return True


class ThirdPartyLevelFilter(logging.Filter):
    """
    Drop DEBUG records of third-party loggers, even if a library enables DEBUG itself (e.g. via OPENAI_LOG).
    """

    def filter(self, record: logging.LogRecord) -> bool:
        is_app_logger = record.name == _APP_LOGGER_NAME or record.name.startswith(f"{_APP_LOGGER_NAME}.")
        return is_app_logger or record.levelno >= logging.INFO


class SensitiveDataFilter(logging.Filter):
    """
    Last line of defense redacting credentials and known PII from formatted messages and tracebacks.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            record.msg = redact(record.getMessage())
            record.args = None
            if record.exc_info and not record.exc_text:
                record.exc_text = logging.Formatter().formatException(record.exc_info)
            if record.exc_text:
                record.exc_text = redact(record.exc_text)
        except Exception:
            pass
        return True


def setup_logging():
    """
    Configure the root logger and Hypercorn loggers based on application settings.
    """
    level = getattr(logging, config.logging.level.value.upper(), logging.INFO)

    # Base logger config
    logging.basicConfig(
        level=level,
        format="%(asctime)s | %(levelname)-8s | %(name)s | request_id=%(request_id)s | %(message)s",
        handlers=[logging.StreamHandler(sys.stdout)],
    )

    # Third-party libraries (openai, httpx, langfuse, ...) may log full payloads or headers at DEBUG level,
    # so DEBUG is enabled only for application loggers.
    root_logger = logging.getLogger()
    root_logger.setLevel(max(level, logging.INFO))
    logging.getLogger(_APP_LOGGER_NAME).setLevel(level)

    for handler in root_logger.handlers:
        if not any(isinstance(f, RequestContextFilter) for f in handler.filters):
            handler.addFilter(RequestContextFilter())
        if not any(isinstance(f, ThirdPartyLevelFilter) for f in handler.filters):
            handler.addFilter(ThirdPartyLevelFilter())
        if not any(isinstance(f, SensitiveDataFilter) for f in handler.filters):
            handler.addFilter(SensitiveDataFilter())

    if config.logging.colors:
        color_formatter = ColoredFormatter(
            "%(log_color)s%(asctime)s | %(levelname)-8s | %(name)s | request_id=%(request_id)s | %(message)s",
            datefmt=None,
            reset=True,
            log_colors={
                "DEBUG": "cyan",
                "INFO": "green",
                "WARNING": "yellow",
                "ERROR": "red",
                "CRITICAL": "red,bg_white",
            },
        )
        for handler in root_logger.handlers:
            handler.setFormatter(color_formatter)

    hypercorn_access = logging.getLogger("hypercorn.access")
    hypercorn_error = logging.getLogger("hypercorn.error")

    hypercorn_access.setLevel(level)
    hypercorn_error.setLevel(level)
