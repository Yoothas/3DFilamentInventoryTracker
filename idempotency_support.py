"""Idempotency cache persistence and fingerprint helpers."""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import logging
from pathlib import Path

from filelock import FileLock


IdempotencyValue = dict[str, str | int | float | bytes]
IdempotencyStore = dict[str, IdempotencyValue]


def reset_idempotency_state(
    store: IdempotencyStore,
    store_file: Path,
    *,
    clear_persistent: bool = True,
) -> None:
    """Clear in-memory idempotency state and optionally delete persisted cache."""
    store.clear()
    if clear_persistent:
        store_file.unlink(missing_ok=True)


def persist_idempotency_store_unlocked(
    *,
    store: IdempotencyStore,
    persistent: bool,
    data_dir: Path,
    store_file: Path,
    lock_file: Path,
    logger: logging.Logger,
) -> None:
    """Persist idempotency cache to disk for restart-safe replay protection."""
    if not persistent:
        return

    payload: dict[str, dict[str, str | int | float]] = {}
    for key, value in store.items():
        body = bytes(value.get('body', b''))
        payload[key] = {
            'storedAtEpoch': float(value.get('storedAtEpoch', 0.0)),
            'requestHash': str(value.get('requestHash', '')),
            'statusCode': int(value.get('statusCode', 200)),
            'mimetype': str(value.get('mimetype', 'application/json')),
            'bodyBase64': base64.b64encode(body).decode('ascii'),
        }

    try:
        data_dir.mkdir(exist_ok=True)
        temp_path = store_file.with_name(f'{store_file.name}.tmp')
        with FileLock(lock_file, timeout=10):
            temp_path.write_text(json.dumps(payload, ensure_ascii=True), encoding='utf-8')
            temp_path.replace(store_file)
    except Exception as exc:
        logger.error('idempotency_store_persist_failed error=%s', exc)


def load_idempotency_store_unlocked(
    *,
    store: IdempotencyStore,
    persistent: bool,
    data_dir: Path,
    store_file: Path,
    lock_file: Path,
    logger: logging.Logger,
) -> None:
    """Load persisted idempotency cache from disk when enabled."""
    if not persistent:
        return

    try:
        data_dir.mkdir(exist_ok=True)
        with FileLock(lock_file, timeout=10):
            if not store_file.exists():
                store.clear()
                return

            raw_payload = json.loads(store_file.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning('idempotency_store_load_failed error=%s', exc)
        store.clear()
        return
    except Exception as exc:
        logger.error('idempotency_store_load_failed error=%s', exc)
        store.clear()
        return

    if not isinstance(raw_payload, dict):
        store.clear()
        return

    hydrated: IdempotencyStore = {}
    for key, value in raw_payload.items():
        if not isinstance(key, str) or not isinstance(value, dict):
            continue

        try:
            body = base64.b64decode(str(value.get('bodyBase64', '')).encode('ascii'), validate=True)
        except (ValueError, binascii.Error):
            continue

        hydrated[key] = {
            'storedAtEpoch': float(value.get('storedAtEpoch', 0.0)),
            'requestHash': str(value.get('requestHash', '')),
            'statusCode': int(value.get('statusCode', 200)),
            'mimetype': str(value.get('mimetype', 'application/json')),
            'body': body,
        }

    store.clear()
    store.update(hydrated)


def prune_idempotency_state_unlocked(
    *,
    store: IdempotencyStore,
    now_epoch: float,
    ttl_seconds: int,
    max_entries: int,
) -> bool:
    """Remove expired and overflow idempotency entries; return True on mutation."""
    changed = False
    stale_before = now_epoch - ttl_seconds
    stale_keys = [
        key
        for key, value in store.items()
        if float(value.get('storedAtEpoch', 0.0)) <= stale_before
    ]
    for key in stale_keys:
        store.pop(key, None)
        changed = True

    if len(store) > max_entries:
        keys_by_oldest = sorted(
            store.keys(),
            key=lambda cache_key: float(store[cache_key].get('storedAtEpoch', 0.0)),
        )
        overflow_count = len(store) - max_entries
        for key in keys_by_oldest[:overflow_count]:
            store.pop(key, None)
            changed = True

    return changed


def build_idempotency_request_hash(
    *,
    method: str,
    path: str,
    content_type: str,
    body: bytes,
) -> str:
    """Build deterministic request fingerprint for idempotency conflict checks."""
    fingerprint = hashlib.sha256()
    fingerprint.update(method.encode('utf-8'))
    fingerprint.update(b'|')
    fingerprint.update(path.encode('utf-8'))
    fingerprint.update(b'|')
    fingerprint.update(content_type.encode('utf-8'))
    fingerprint.update(b'|')
    fingerprint.update(body)
    return fingerprint.hexdigest()


def build_idempotency_scope_key(
    *,
    client_ip: str,
    auth_scope: str,
    method: str,
    path: str,
    idempotency_key: str,
) -> str:
    """Return cache key scope for request idempotency lookups."""
    return f'{client_ip}|{auth_scope}|{method}|{path}|{idempotency_key}'