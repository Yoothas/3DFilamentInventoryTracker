"""Backup and restore utilities for application state."""
from __future__ import annotations

from contextlib import ExitStack
import json
import hashlib
import os
import re
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from filelock import FileLock

import storage
import workflow_storage

BACKUP_DIR = Path(__file__).parent / 'backups'
BACKUP_PREFIX = 'inventory_backup_'
DEFAULT_MAX_BACKUPS = 30
SAFE_FILENAME_RE = re.compile(r'^[A-Za-z0-9._-]+$')
SAFE_LABEL_RE = re.compile(r'[^A-Za-z0-9_-]+')


class BackupError(Exception):
    """Raised when backup or restore operations fail."""


def _managed_backup_files() -> dict[str, dict[str, Any]]:
    return {
        'data/filaments.json': {'path': storage.DATA_FILE, 'json': True},
        'data/api_key.txt': {'path': storage.DATA_DIR / 'api_key.txt', 'json': False},
        'data/admin_api_key.txt': {'path': storage.DATA_DIR / 'admin_api_key.txt', 'json': False},
        'data/session_secret.txt': {'path': storage.DATA_DIR / 'session_secret.txt', 'json': False},
        'data/users.json': {'path': workflow_storage.USERS_FILE, 'json': True},
        'data/change_requests.json': {'path': workflow_storage.REQUESTS_FILE, 'json': True},
        'data/idempotency_cache.json': {'path': storage.DATA_DIR / 'idempotency_cache.json', 'json': True},
    }


def _managed_lock_files() -> list[Path]:
    return [
        storage.LOCK_FILE,
        storage.DATA_DIR / 'api_key.txt.lock',
        storage.DATA_DIR / 'admin_api_key.txt.lock',
        storage.DATA_DIR / 'session_secret.txt.lock',
        workflow_storage.USERS_LOCK_FILE,
        workflow_storage.REQUESTS_LOCK_FILE,
        storage.DATA_DIR / 'idempotency_cache.json.lock',
    ]


def _state_files_exist() -> bool:
    return any(descriptor['path'].exists() for descriptor in _managed_backup_files().values())


def _acquire_state_locks() -> ExitStack:
    stack = ExitStack()
    for lock_path in _managed_lock_files():
        stack.enter_context(FileLock(lock_path, timeout=10))
    return stack


def _sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _safe_int(value: str, fallback: int) -> int:
    try:
        parsed = int(value)
        return parsed if parsed > 0 else fallback
    except (TypeError, ValueError):
        return fallback


def _max_backups() -> int:
    return _safe_int(os.environ.get('BACKUP_MAX_COUNT', str(DEFAULT_MAX_BACKUPS)), DEFAULT_MAX_BACKUPS)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _safe_label(label: str) -> str:
    value = SAFE_LABEL_RE.sub('_', (label or '').strip())
    return value[:32].strip('_')


def _build_backup_filename(label: str = '') -> str:
    timestamp = _utc_now().strftime('%Y%m%d_%H%M%SZ')
    clean_label = _safe_label(label)
    if clean_label:
        return f'{BACKUP_PREFIX}{timestamp}_{clean_label}.zip'
    return f'{BACKUP_PREFIX}{timestamp}.zip'


def _allocate_backup_path(label: str = '') -> Path:
    """Allocate a unique backup path, avoiding same-second filename collisions."""
    base_name = _build_backup_filename(label)
    base_path = BACKUP_DIR / base_name
    if not base_path.exists():
        return base_path

    stem = base_path.stem
    suffix = base_path.suffix
    counter = 1
    while True:
        candidate = BACKUP_DIR / f'{stem}_{counter}{suffix}'
        if not candidate.exists():
            return candidate
        counter += 1


def _json_timestamp_from_epoch(epoch_seconds: float) -> str:
    return datetime.fromtimestamp(epoch_seconds, timezone.utc).isoformat()


def _iter_backup_files() -> list[Path]:
    if not BACKUP_DIR.exists():
        return []
    backups = [
        path
        for path in BACKUP_DIR.glob(f'{BACKUP_PREFIX}*.zip')
        if path.is_file()
    ]
    backups.sort(key=lambda path: path.stat().st_mtime, reverse=True)
    return backups


def _write_backup_zip(zip_path: Path) -> dict[str, Any]:
    entries: list[str] = []
    checksums: dict[str, str] = {}
    with zipfile.ZipFile(zip_path, mode='w', compression=zipfile.ZIP_DEFLATED) as archive:
        for archive_name, descriptor in _managed_backup_files().items():
            source_path = descriptor['path']
            if not source_path.exists():
                continue

            payload = source_path.read_bytes()
            archive.writestr(archive_name, payload)
            entries.append(archive_name)
            checksums[archive_name] = _sha256_bytes(payload)

        metadata = {
            'createdAt': _utc_now().isoformat(),
            'files': entries,
            'checksumAlgorithm': 'sha256',
            'checksums': checksums,
        }
        archive.writestr('metadata.json', json.dumps(metadata, ensure_ascii=True, indent=2))

    return {
        'filename': zip_path.name,
        'sizeBytes': zip_path.stat().st_size,
        'createdAt': _json_timestamp_from_epoch(zip_path.stat().st_mtime),
        'files': entries,
    }


def prune_old_backups(max_backups: int | None = None) -> int:
    """Remove old backups, keeping only the newest `max_backups` files."""
    limit = max_backups if max_backups is not None else _max_backups()
    backups = _iter_backup_files()
    removed = 0
    for path in backups[limit:]:
        path.unlink(missing_ok=True)
        removed += 1
    return removed


def create_backup(label: str = '') -> dict[str, Any]:
    """Create a backup zip from application state files."""
    storage.DATA_DIR.mkdir(parents=True, exist_ok=True)
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)

    with _acquire_state_locks():
        backup_path = _allocate_backup_path(label)
        backup_info = _write_backup_zip(backup_path)

    removed = prune_old_backups()
    if removed:
        backup_info['prunedCount'] = removed

    return backup_info


def list_backups() -> list[dict[str, Any]]:
    """List available backups, newest first."""
    records: list[dict[str, Any]] = []
    for path in _iter_backup_files():
        records.append(
            {
                'filename': path.name,
                'sizeBytes': path.stat().st_size,
                'createdAt': _json_timestamp_from_epoch(path.stat().st_mtime),
            }
        )
    return records


def _safe_backup_filename(filename: str) -> str:
    value = (filename or '').strip()
    value = Path(value).name
    if not value:
        raise BackupError('filename is required')
    if not value.endswith('.zip'):
        raise BackupError('backup filename must end with .zip')
    if not SAFE_FILENAME_RE.fullmatch(value):
        raise BackupError('backup filename contains invalid characters')
    if not value.startswith(BACKUP_PREFIX):
        raise BackupError(f'backup filename must start with {BACKUP_PREFIX}')
    return value


def _read_backup_payloads(archive_path: Path) -> dict[str, bytes]:
    try:
        with zipfile.ZipFile(archive_path, mode='r') as archive:
            members = set(archive.namelist())
            if 'data/filaments.json' not in members:
                raise BackupError('backup is missing data/filaments.json')

            metadata: dict[str, Any] = {}
            if 'metadata.json' in members:
                try:
                    metadata = json.loads(archive.read('metadata.json').decode('utf-8'))
                except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                    raise BackupError('backup metadata.json is invalid') from exc

            raw_checksums = metadata.get('checksums', {}) if isinstance(metadata, dict) else {}
            expected_checksums: dict[str, str] = raw_checksums if isinstance(raw_checksums, dict) else {}

            payloads: dict[str, bytes] = {}
            for archive_name, descriptor in _managed_backup_files().items():
                if archive_name not in members:
                    continue

                payload = archive.read(archive_name)
                if descriptor['json']:
                    try:
                        json.loads(payload.decode('utf-8'))
                    except UnicodeDecodeError as exc:
                        raise BackupError(f'backup {archive_name} is not valid UTF-8') from exc
                    except json.JSONDecodeError as exc:
                        raise BackupError(f'backup {archive_name} is not valid JSON') from exc

                expected_checksum = str(expected_checksums.get(archive_name, '') or '')
                if expected_checksum and _sha256_bytes(payload) != expected_checksum:
                    raise BackupError(f'backup integrity check failed for {archive_name}')

                payloads[archive_name] = payload

            return payloads
    except zipfile.BadZipFile as exc:
        raise BackupError('invalid backup archive format') from exc


def _atomic_write(path: Path, payload: bytes) -> None:
    temp_path = path.with_name(f'{path.name}.tmp')
    temp_path.write_bytes(payload)
    temp_path.replace(path)


def restore_backup(filename: str) -> dict[str, Any]:
    """Restore application state files from a backup zip."""
    backup_name = _safe_backup_filename(filename)
    archive_path = BACKUP_DIR / backup_name
    if not archive_path.exists() or not archive_path.is_file():
        raise FileNotFoundError(backup_name)

    payloads = _read_backup_payloads(archive_path)
    managed_files = _managed_backup_files()

    pre_restore_backup = None
    with _acquire_state_locks():
        storage.DATA_DIR.mkdir(parents=True, exist_ok=True)
        if _state_files_exist():
            pre_restore_backup = _write_backup_zip(_allocate_backup_path('pre_restore'))

        for archive_name, payload in payloads.items():
            destination = managed_files[archive_name]['path']
            destination.parent.mkdir(parents=True, exist_ok=True)
            _atomic_write(destination, payload)

    result: dict[str, Any] = {
        'filename': backup_name,
        'restoredAt': _utc_now().isoformat(),
        'dataFile': str(storage.DATA_FILE),
    }
    if pre_restore_backup:
        result['preRestoreBackup'] = pre_restore_backup['filename']

    return result
