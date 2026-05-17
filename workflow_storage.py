"""Storage helpers for auth users and approval workflow requests.

Keeps implementation file-based and lock-safe to match the existing inventory
storage pattern.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Callable, Dict, List, TypeVar

from filelock import FileLock, Timeout

from storage import DATA_DIR

USERS_FILE = DATA_DIR / 'users.json'
USERS_LOCK_FILE = DATA_DIR / 'users.json.lock'
REQUESTS_FILE = DATA_DIR / 'change_requests.json'
REQUESTS_LOCK_FILE = DATA_DIR / 'change_requests.json.lock'

LOGGER = logging.getLogger('filament_api.workflow_storage')

_T = TypeVar('_T')


class WorkflowStorageError(RuntimeError):
    """Raised when workflow storage cannot be read or written safely."""


def _ensure_json_list_file(file_path: Path) -> None:
    DATA_DIR.mkdir(exist_ok=True)
    if not file_path.exists():
        file_path.write_text('[]', encoding='utf-8')


def ensure_workflow_files() -> None:
    """Create workflow storage files when missing."""
    _ensure_json_list_file(USERS_FILE)
    _ensure_json_list_file(REQUESTS_FILE)


def _read_json_list_unlocked(file_path: Path, label: str) -> List[Dict[str, Any]]:
    """Read a list payload while caller already holds the matching lock."""
    if not file_path.exists():
        raise WorkflowStorageError(f'{label} file missing: {file_path}')

    try:
        data = json.loads(file_path.read_text(encoding='utf-8'))
    except json.JSONDecodeError as exc:
        raise WorkflowStorageError(f'{label} JSON is malformed') from exc
    except OSError as exc:
        raise WorkflowStorageError(f'{label} file read failed') from exc

    if not isinstance(data, list):
        raise WorkflowStorageError(f'{label} JSON has unexpected shape')

    clean: List[Dict[str, Any]] = []
    for raw in data:
        if isinstance(raw, dict):
            clean.append(raw)
    return clean


def _write_json_list_unlocked(file_path: Path, rows: List[Dict[str, Any]], label: str) -> None:
    """Write a list payload while caller already holds the matching lock."""
    temp_path = file_path.with_name(f'{file_path.name}.tmp')
    try:
        temp_path.write_text(json.dumps(rows, indent=2), encoding='utf-8')
        temp_path.replace(file_path)
    except OSError as exc:
        try:
            temp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise WorkflowStorageError(f'{label} file write failed') from exc


def _mutate_json_list(
    file_path: Path,
    lock_path: Path,
    label: str,
    mutator: Callable[[List[Dict[str, Any]]], _T],
) -> _T:
    """Read, mutate, and persist a list under one cross-process lock."""
    try:
        with FileLock(lock_path, timeout=10):
            rows = _read_json_list_unlocked(file_path, label)
            result = mutator(rows)
            _write_json_list_unlocked(file_path, rows, label)
            return result
    except Timeout as exc:
        LOGGER.error('%s_lock_timeout file=%s error=%s', label, file_path, exc)
        raise WorkflowStorageError(f'{label} lock timeout during mutation') from exc


def read_users() -> List[Dict[str, Any]]:
    """Read users with lock safety."""
    try:
        with FileLock(USERS_LOCK_FILE, timeout=10):
            return _read_json_list_unlocked(USERS_FILE, 'users')
    except Timeout as exc:
        LOGGER.error('users_lock_timeout file=%s error=%s', USERS_FILE, exc)
        raise WorkflowStorageError('users lock timeout during read') from exc


def mutate_users(mutator: Callable[[List[Dict[str, Any]]], _T]) -> _T:
    """Mutate users with lock safety."""
    return _mutate_json_list(USERS_FILE, USERS_LOCK_FILE, 'users', mutator)


def read_change_requests() -> List[Dict[str, Any]]:
    """Read approval requests with lock safety."""
    try:
        with FileLock(REQUESTS_LOCK_FILE, timeout=10):
            return _read_json_list_unlocked(REQUESTS_FILE, 'change_requests')
    except Timeout as exc:
        LOGGER.error('change_requests_lock_timeout file=%s error=%s', REQUESTS_FILE, exc)
        raise WorkflowStorageError('change requests lock timeout during read') from exc


def mutate_change_requests(mutator: Callable[[List[Dict[str, Any]]], _T]) -> _T:
    """Mutate approval requests with lock safety."""
    return _mutate_json_list(REQUESTS_FILE, REQUESTS_LOCK_FILE, 'change_requests', mutator)
