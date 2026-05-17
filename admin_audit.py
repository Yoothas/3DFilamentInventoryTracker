"""Tamper-evident admin audit trail helpers."""
from __future__ import annotations

import hashlib
import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

LOG_DIR = Path(__file__).parent / 'logs'
AUDIT_LOG_FILE = LOG_DIR / 'admin_audit.log'
AUDIT_LOCK = threading.Lock()
_LAST_HASH: str | None = None


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _stable_dumps(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=True, sort_keys=True, separators=(',', ':'))


def reset_audit_state() -> None:
    """Reset in-memory audit cache (used by tests)."""
    global _LAST_HASH
    with AUDIT_LOCK:
        _LAST_HASH = None


def _load_last_hash_unlocked() -> str:
    global _LAST_HASH
    if _LAST_HASH is not None:
        return _LAST_HASH

    if not AUDIT_LOG_FILE.exists():
        _LAST_HASH = ''
        return _LAST_HASH

    try:
        lines = AUDIT_LOG_FILE.read_text(encoding='utf-8').splitlines()
    except OSError:
        _LAST_HASH = ''
        return _LAST_HASH

    for line in reversed(lines):
        if not line.strip():
            continue
        try:
            payload = json.loads(line)
        except json.JSONDecodeError:
            _LAST_HASH = ''
            return _LAST_HASH
        _LAST_HASH = str(payload.get('entryHash', '') or '')
        return _LAST_HASH

    _LAST_HASH = ''
    return _LAST_HASH


def _entry_hash(payload: dict[str, Any]) -> str:
    canonical = _stable_dumps(payload).encode('utf-8')
    return hashlib.sha256(canonical).hexdigest()


def record_admin_event(
    action: str,
    status: str,
    ip_address: str,
    path: str,
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Append a tamper-evident admin audit record and return the entry."""
    LOG_DIR.mkdir(parents=True, exist_ok=True)

    with AUDIT_LOCK:
        prev_hash = _load_last_hash_unlocked()
        base_payload = {
            'timestamp': _utc_now(),
            'action': action,
            'status': status,
            'ip': ip_address,
            'path': path,
            'details': details or {},
            'prevHash': prev_hash,
        }
        entry_hash = _entry_hash(base_payload)
        record = {**base_payload, 'entryHash': entry_hash}

        with open(AUDIT_LOG_FILE, 'a', encoding='utf-8') as audit_file:
            audit_file.write(json.dumps(record, ensure_ascii=True))
            audit_file.write('\n')

        global _LAST_HASH
        _LAST_HASH = entry_hash
        return record


def tail_admin_events(limit: int = 50) -> list[dict[str, Any]]:
    """Return up to `limit` newest admin audit entries."""
    if limit <= 0:
        return []

    if not AUDIT_LOG_FILE.exists():
        return []

    lines = AUDIT_LOG_FILE.read_text(encoding='utf-8').splitlines()
    results: list[dict[str, Any]] = []

    for line in reversed(lines):
        if not line.strip():
            continue
        try:
            payload = json.loads(line)
        except json.JSONDecodeError:
            payload = {
                'parseError': True,
                'raw': line,
            }
        results.append(payload)
        if len(results) >= limit:
            break

    return list(reversed(results))


def verify_admin_audit_chain(max_entries: int = 5000) -> dict[str, Any]:
    """Verify hash-chain integrity of admin audit records."""
    if max_entries <= 0:
        max_entries = 1

    if not AUDIT_LOG_FILE.exists():
        return {
            'valid': True,
            'count': 0,
            'lastHash': '',
        }

    lines = AUDIT_LOG_FILE.read_text(encoding='utf-8').splitlines()
    if len(lines) > max_entries:
        lines = lines[-max_entries:]

    prev_hash = ''
    count = 0

    for index, line in enumerate(lines):
        if not line.strip():
            continue

        try:
            payload = json.loads(line)
        except json.JSONDecodeError:
            return {
                'valid': False,
                'count': count,
                'failedIndex': index,
                'error': 'invalid JSON line in audit log',
            }

        entry_hash = str(payload.get('entryHash', '') or '')
        chain_prev = str(payload.get('prevHash', '') or '')

        if chain_prev != prev_hash:
            return {
                'valid': False,
                'count': count,
                'failedIndex': index,
                'error': 'prevHash mismatch',
                'expectedPrevHash': prev_hash,
                'actualPrevHash': chain_prev,
            }

        base_payload = dict(payload)
        base_payload.pop('entryHash', None)
        expected_hash = _entry_hash(base_payload)
        if entry_hash != expected_hash:
            return {
                'valid': False,
                'count': count,
                'failedIndex': index,
                'error': 'entryHash mismatch',
            }

        prev_hash = entry_hash
        count += 1

    return {
        'valid': True,
        'count': count,
        'lastHash': prev_hash,
    }
