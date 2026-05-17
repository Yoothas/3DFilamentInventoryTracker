#!/usr/bin/env python3
"""API server entrypoint for local and non-dev runs."""
from __future__ import annotations

import argparse
import os
from typing import Sequence

from runtime_defaults import (
    DEFAULT_API_LOG_FILE,
    DEFAULT_APP_ENV,
    DEFAULT_LOCAL_HOST,
    DEFAULT_OPERATOR_API_PORT,
    DEFAULT_WAITRESS_THREADS,
)


def _positive_int(raw_value: str, fallback: int) -> int:
    try:
        parsed = int(raw_value)
        return parsed if parsed > 0 else fallback
    except (TypeError, ValueError):
        return fallback


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parse command-line options for the API runtime path."""
    parser = argparse.ArgumentParser(
        description='Run the filament inventory API with explicit host and port settings.',
    )
    parser.add_argument(
        '--host',
        default=os.environ.get('HOST', DEFAULT_LOCAL_HOST),
        help=f'Bind host (default: {DEFAULT_LOCAL_HOST})',
    )
    parser.add_argument(
        '--port',
        type=int,
        default=_positive_int(os.environ.get('PORT', str(DEFAULT_OPERATOR_API_PORT)), DEFAULT_OPERATOR_API_PORT),
        help=f'Bind port (default: {DEFAULT_OPERATOR_API_PORT})',
    )
    parser.add_argument(
        '--app-env',
        default=os.environ.get('APP_ENV', DEFAULT_APP_ENV),
        help=f'Application environment (default: {DEFAULT_APP_ENV})',
    )
    parser.add_argument(
        '--waitress-threads',
        type=int,
        default=_positive_int(
            os.environ.get('WAITRESS_THREADS', str(DEFAULT_WAITRESS_THREADS)),
            DEFAULT_WAITRESS_THREADS,
        ),
        help=f'Waitress thread count for non-dev runs (default: {DEFAULT_WAITRESS_THREADS})',
    )
    parser.add_argument(
        '--log-file',
        default=os.environ.get('LOG_FILE', DEFAULT_API_LOG_FILE),
        help=f'Relative or absolute log file path (default: {DEFAULT_API_LOG_FILE})',
    )
    return parser.parse_args(argv)


def apply_runtime_environment(args: argparse.Namespace) -> None:
    """Apply runtime options before importing the Flask app module."""
    host = str(args.host or '').strip() or DEFAULT_LOCAL_HOST
    port = int(args.port)
    waitress_threads = int(args.waitress_threads)
    app_env = str(args.app_env or '').strip() or DEFAULT_APP_ENV
    log_file = str(args.log_file or '').strip() or DEFAULT_API_LOG_FILE

    if port <= 0:
        raise ValueError('port must be a positive integer')
    if waitress_threads <= 0:
        raise ValueError('waitress_threads must be a positive integer')

    os.environ['HOST'] = host
    os.environ['PORT'] = str(port)
    os.environ['APP_ENV'] = app_env
    os.environ['WAITRESS_THREADS'] = str(waitress_threads)
    os.environ['LOG_FILE'] = log_file
    os.environ.setdefault('FLASK_DEBUG', 'false')


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    apply_runtime_environment(args)

    from app import run_api_server

    run_api_server()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())