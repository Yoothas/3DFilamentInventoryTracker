"""Logging setup helpers with structured output and rotation."""
import json
import logging
import os
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path

LOG_DIR = Path(__file__).parent / 'logs'
DEFAULT_LOG_LEVEL = 'INFO'
DEFAULT_LOG_MAX_BYTES = 5 * 1024 * 1024
DEFAULT_LOG_BACKUP_COUNT = 5


class JsonLogFormatter(logging.Formatter):
    """Format log records as JSON lines for easier parsing."""

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            'timestamp': datetime.now(timezone.utc).isoformat(),
            'level': record.levelname,
            'logger': record.name,
            'message': record.getMessage(),
        }

        if record.exc_info:
            payload['exception'] = self.formatException(record.exc_info)

        return json.dumps(payload, ensure_ascii=True)


def _safe_int(value: str, fallback: int) -> int:
    try:
        parsed = int(value)
        return parsed if parsed > 0 else fallback
    except (TypeError, ValueError):
        return fallback


def configure_logger(logger_name: str, default_log_file: str) -> logging.Logger:
    """Create (or reuse) a configured logger with rotating file + console output."""
    logger = logging.getLogger(logger_name)
    if logger.handlers:
        return logger

    LOG_DIR.mkdir(exist_ok=True)

    log_level_name = os.environ.get('LOG_LEVEL', DEFAULT_LOG_LEVEL).upper()
    log_level = getattr(logging, log_level_name, logging.INFO)

    log_max_bytes = _safe_int(
        os.environ.get('LOG_MAX_BYTES', str(DEFAULT_LOG_MAX_BYTES)),
        DEFAULT_LOG_MAX_BYTES,
    )
    log_backup_count = _safe_int(
        os.environ.get('LOG_BACKUP_COUNT', str(DEFAULT_LOG_BACKUP_COUNT)),
        DEFAULT_LOG_BACKUP_COUNT,
    )

    configured_log_file = os.environ.get('LOG_FILE', '').strip()
    if configured_log_file:
        log_file_path = Path(configured_log_file)
        if not log_file_path.is_absolute():
            log_file_path = LOG_DIR / log_file_path
    else:
        log_file_path = LOG_DIR / default_log_file

    log_file_path.parent.mkdir(parents=True, exist_ok=True)

    formatter = JsonLogFormatter()

    file_handler = RotatingFileHandler(
        log_file_path,
        maxBytes=log_max_bytes,
        backupCount=log_backup_count,
        encoding='utf-8',
    )
    file_handler.setFormatter(formatter)

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)

    logger.setLevel(log_level)
    logger.addHandler(file_handler)
    logger.addHandler(console_handler)
    logger.propagate = False

    logger.info(
        'logger_initialized log_file=%s level=%s max_bytes=%s backups=%s',
        log_file_path,
        logging.getLevelName(log_level),
        log_max_bytes,
        log_backup_count,
    )

    return logger
