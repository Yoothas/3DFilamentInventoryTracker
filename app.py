import hashlib
import ipaddress
import json
import logging
import os
import re
import secrets
import threading
import time
from collections import defaultdict, deque
from datetime import datetime
from functools import wraps
from uuid import uuid4

from filelock import FileLock
from flask import Flask, Response, abort, g, jsonify, request, session
from werkzeug.security import check_password_hash, generate_password_hash

from admin_audit import (
    record_admin_event,
    tail_admin_events,
    verify_admin_audit_chain,
)
from backup_manager import (
    BackupError,
    create_backup,
    list_backups,
    restore_backup,
)
from idempotency_support import (
    build_idempotency_request_hash,
    build_idempotency_scope_key,
)
from idempotency_support import (
    load_idempotency_store_unlocked as load_idempotency_cache_unlocked,
)
from idempotency_support import (
    persist_idempotency_store_unlocked as persist_idempotency_cache_unlocked,
)
from idempotency_support import (
    prune_idempotency_state_unlocked as prune_idempotency_cache_unlocked,
)
from idempotency_support import (
    reset_idempotency_state as reset_idempotency_cache_state,
)
from logging_setup import configure_logger
from maintenance_state import (
    reset_maintenance_state as reset_runtime_maintenance_state,
)
from maintenance_state import (
    set_maintenance_state as set_runtime_maintenance_state,
)
from maintenance_state import (
    snapshot_maintenance_state,
)
from models import (
    VALID_DIAMETERS,
    VALID_MATERIALS,
    Filament,
    build_color_summary,
    filament_bundle_key,
    parse_brand_values,
    parse_color_values,
)
from runtime_defaults import (
    DEFAULT_ALLOWED_ORIGINS,
    DEFAULT_APP_ENV,
    DEFAULT_FLASK_DEV_API_PORT,
    DEFAULT_LOCAL_HOST,
    DEFAULT_WAITRESS_THREADS,
)
from startup_validation import (
    BootstrapConfigurationError,
    StartupValidationError,
    validate_admin_allowlist_configuration,
    validate_bootstrap_users,
    validate_missing_bootstrap_credentials,
    validate_secret_value,
    validate_session_cookie_configuration,
    validate_startup_configuration,
)
from storage import (
    DATA_DIR,
    StorageError,
    ensure_data_file,
    mutate_filaments,
    read_filaments,
)
from workflow_storage import (
    WorkflowStorageError,
    ensure_workflow_files,
    mutate_change_requests,
    mutate_users,
    read_change_requests,
    read_users,
)

app = Flask(__name__)


def _safe_positive_int(raw: str, fallback: int) -> int:
    """Parse positive integer env vars with fallback on invalid values."""
    try:
        value = int(raw)
        return value if value > 0 else fallback
    except (TypeError, ValueError):
        return fallback

# Configuration
PORT = int(os.environ.get('PORT', DEFAULT_FLASK_DEV_API_PORT))  # Default to 5000 for direct Flask dev runs
HOST = os.environ.get('HOST', DEFAULT_LOCAL_HOST).strip() or DEFAULT_LOCAL_HOST
DEBUG = os.environ.get('FLASK_DEBUG', 'false').lower() in ('1', 'true', 'yes')
APP_ENV = (os.environ.get('APP_ENV', DEFAULT_APP_ENV) or DEFAULT_APP_ENV).strip().lower()
IS_DEV_MODE = APP_ENV in ('dev', 'development', 'test') or DEBUG
WAITRESS_THREADS = _safe_positive_int(
    os.environ.get('WAITRESS_THREADS', str(DEFAULT_WAITRESS_THREADS)),
    DEFAULT_WAITRESS_THREADS,
)
ALLOWED_ORIGINS_RAW = os.environ.get('ALLOWED_ORIGINS', DEFAULT_ALLOWED_ORIGINS)
ALLOWED_ORIGINS = tuple(
    origin.strip() for origin in ALLOWED_ORIGINS_RAW.split(',') if origin.strip()
)
ALLOW_ALL_ORIGINS = '*' in ALLOWED_ORIGINS
PRINT_API_KEY = os.environ.get('PRINT_API_KEY', 'false').lower() in ('1', 'true', 'yes')
PRINT_ADMIN_API_KEY = os.environ.get('PRINT_ADMIN_API_KEY', 'false').lower() in ('1', 'true', 'yes')
API_KEY_FILE = DATA_DIR / 'api_key.txt'
API_KEY_LOCK_FILE = DATA_DIR / 'api_key.txt.lock'
ADMIN_API_KEY_FILE = DATA_DIR / 'admin_api_key.txt'
ADMIN_API_KEY_LOCK_FILE = DATA_DIR / 'admin_api_key.txt.lock'
SESSION_SECRET_FILE = DATA_DIR / 'session_secret.txt'
SESSION_SECRET_LOCK_FILE = DATA_DIR / 'session_secret.txt.lock'
MAX_STRING_LENGTH = 200  # Maximum length for user-supplied text fields
MAX_REQUEST_BODY_BYTES = _safe_positive_int(os.environ.get('MAX_REQUEST_BODY_BYTES', '1000000'), 1000000)
RATE_LIMIT_ENABLED = os.environ.get('RATE_LIMIT_ENABLED', 'true').lower() in ('1', 'true', 'yes')
RATE_LIMIT_WINDOW_SECONDS = _safe_positive_int(os.environ.get('RATE_LIMIT_WINDOW_SECONDS', '60'), 60)
RATE_LIMIT_MAX_READ_REQUESTS = _safe_positive_int(
    os.environ.get('RATE_LIMIT_MAX_READ_REQUESTS', '300'),
    300,
)
RATE_LIMIT_MAX_WRITE_REQUESTS = _safe_positive_int(
    os.environ.get('RATE_LIMIT_MAX_WRITE_REQUESTS', '120'),
    120,
)
MAINTENANCE_MODE_DEFAULT = os.environ.get('MAINTENANCE_MODE', 'false').lower() in ('1', 'true', 'yes')
MAINTENANCE_DEFAULT_REASON = os.environ.get('MAINTENANCE_REASON', 'Scheduled maintenance')
TRUST_PROXY = os.environ.get('TRUST_PROXY', 'false').lower() in ('1', 'true', 'yes')
ADMIN_ALLOWED_IPS_RAW = os.environ.get('ADMIN_ALLOWED_IPS', '127.0.0.1,::1')
ADMIN_ALLOWED_IPS = tuple(
    entry.strip()
    for entry in ADMIN_ALLOWED_IPS_RAW.split(',')
    if entry.strip()
)
ADMIN_AUDIT_ENABLED = os.environ.get('ADMIN_AUDIT_ENABLED', 'true').lower() in ('1', 'true', 'yes')
ADMIN_AUTH_LOCKOUT_ENABLED = os.environ.get('ADMIN_AUTH_LOCKOUT_ENABLED', 'true').lower() in ('1', 'true', 'yes')
ADMIN_AUTH_WINDOW_SECONDS = _safe_positive_int(os.environ.get('ADMIN_AUTH_WINDOW_SECONDS', '300'), 300)
ADMIN_AUTH_MAX_FAILURES = _safe_positive_int(os.environ.get('ADMIN_AUTH_MAX_FAILURES', '5'), 5)
ADMIN_AUTH_LOCKOUT_SECONDS = _safe_positive_int(os.environ.get('ADMIN_AUTH_LOCKOUT_SECONDS', '900'), 900)
IDEMPOTENCY_ENABLED = os.environ.get('IDEMPOTENCY_ENABLED', 'true').lower() in ('1', 'true', 'yes')
IDEMPOTENCY_REQUIRED_FOR_WRITE = os.environ.get('IDEMPOTENCY_REQUIRED_FOR_WRITE', 'false').lower() in ('1', 'true', 'yes')
IDEMPOTENCY_KEY_TTL_SECONDS = _safe_positive_int(os.environ.get('IDEMPOTENCY_KEY_TTL_SECONDS', '3600'), 3600)
IDEMPOTENCY_MAX_KEY_LENGTH = _safe_positive_int(os.environ.get('IDEMPOTENCY_MAX_KEY_LENGTH', '128'), 128)
IDEMPOTENCY_PERSISTENT = os.environ.get('IDEMPOTENCY_PERSISTENT', 'true').lower() in ('1', 'true', 'yes')
IDEMPOTENCY_MAX_ENTRIES = _safe_positive_int(os.environ.get('IDEMPOTENCY_MAX_ENTRIES', '2000'), 2000)
IDEMPOTENCY_STORE_FILE = DATA_DIR / 'idempotency_cache.json'
IDEMPOTENCY_STORE_LOCK_FILE = DATA_DIR / 'idempotency_cache.json.lock'
SECURITY_HEADERS_ENABLED = os.environ.get('SECURITY_HEADERS_ENABLED', 'true').lower() in ('1', 'true', 'yes')
SECURITY_PERMISSIONS_POLICY = 'geolocation=(), microphone=(), camera=(), payment=(), usb=()'
ADMIN_NO_STORE_CACHE_CONTROL = 'no-store, no-cache, must-revalidate, max-age=0'
DEV_DEFAULT_ADMIN_PASSWORD = 'admin123'
DEV_DEFAULT_USER_PASSWORD = 'operator123'
DEFAULT_ADMIN_USERNAME = os.environ.get('DEFAULT_ADMIN_USERNAME', 'admin').strip() or 'admin'
DEFAULT_ADMIN_PASSWORD = os.environ.get(
    'DEFAULT_ADMIN_PASSWORD',
    DEV_DEFAULT_ADMIN_PASSWORD if IS_DEV_MODE else '',
).strip()
DEFAULT_USER_USERNAME = os.environ.get('DEFAULT_USER_USERNAME', 'operator').strip() or 'operator'
DEFAULT_USER_PASSWORD = os.environ.get(
    'DEFAULT_USER_PASSWORD',
    DEV_DEFAULT_USER_PASSWORD if IS_DEV_MODE else '',
).strip()
SESSION_COOKIE_SECURE = os.environ.get('SESSION_COOKIE_SECURE', 'false').lower() in ('1', 'true', 'yes')
_session_cookie_samesite_raw = (os.environ.get('SESSION_COOKIE_SAMESITE', 'Lax') or 'Lax').strip()
SESSION_COOKIE_SAMESITE = (
    'None'
    if _session_cookie_samesite_raw.lower() == 'none'
    else _session_cookie_samesite_raw.capitalize()
)
VALID_SESSION_COOKIE_SAMESITE = frozenset({'Lax', 'Strict', 'None'})
SENSITIVE_REQUEST_ACTIONS = {
    'delete_item',
    'archive_item',
    'edit_quantity',
    'stock_correction',
    'mark_consumed',
}
LOGGER = configure_logger('filament_api', 'api.log')
app.config['MAX_CONTENT_LENGTH'] = MAX_REQUEST_BODY_BYTES

RATE_LIMIT_MUTATING_METHODS = {'POST', 'PUT', 'DELETE', 'PATCH'}
RATE_LIMIT_BUCKETS: dict[str, dict[str, deque[float]]] = {
    'read': defaultdict(deque),
    'write': defaultdict(deque),
}
RATE_LIMIT_LOCK = threading.Lock()
_initial_maintenance_state = reset_runtime_maintenance_state(
    default_enabled=MAINTENANCE_MODE_DEFAULT,
    default_reason=MAINTENANCE_DEFAULT_REASON,
    updated_at=datetime.now().isoformat(),
)
MAINTENANCE_MODE = bool(_initial_maintenance_state['enabled'])
MAINTENANCE_REASON = str(_initial_maintenance_state['reason'])
MAINTENANCE_UPDATED_AT = str(_initial_maintenance_state['updatedAt'])
MAINTENANCE_LOCK = threading.Lock()
ADMIN_AUTH_FAILURES: dict[str, deque[float]] = defaultdict(deque)
ADMIN_AUTH_LOCKOUT_UNTIL: dict[str, float] = {}
ADMIN_AUTH_LOCK = threading.Lock()
IDEMPOTENCY_STORE: dict[str, dict[str, str | int | float | bytes]] = {}
IDEMPOTENCY_LOCK = threading.Lock()


def _apply_maintenance_state_snapshot(state: dict[str, str | bool]) -> dict[str, str | bool]:
    """Synchronize maintenance globals from a validated state snapshot."""
    global MAINTENANCE_MODE, MAINTENANCE_REASON, MAINTENANCE_UPDATED_AT

    MAINTENANCE_MODE = bool(state['enabled'])
    MAINTENANCE_REASON = str(state['reason'])
    MAINTENANCE_UPDATED_AT = str(state['updatedAt'])
    return snapshot_maintenance_state(
        enabled=MAINTENANCE_MODE,
        reason=MAINTENANCE_REASON,
        updated_at=MAINTENANCE_UPDATED_AT,
    )


def reset_rate_limit_state() -> None:
    """Clear in-memory rate limiting buckets (used in tests)."""
    with RATE_LIMIT_LOCK:
        for bucket in RATE_LIMIT_BUCKETS.values():
            bucket.clear()


def reset_admin_auth_state() -> None:
    """Clear in-memory admin auth failure counters (used in tests)."""
    with ADMIN_AUTH_LOCK:
        ADMIN_AUTH_FAILURES.clear()
        ADMIN_AUTH_LOCKOUT_UNTIL.clear()


def reset_idempotency_state(clear_persistent: bool = True) -> None:
    """Clear idempotency state (used in tests)."""
    with IDEMPOTENCY_LOCK:
        reset_idempotency_cache_state(
            IDEMPOTENCY_STORE,
            IDEMPOTENCY_STORE_FILE,
            clear_persistent=clear_persistent,
        )


def _host_is_loopback(host: str) -> bool:
    """Return True when configured host is local-only."""
    from startup_validation import host_is_loopback

    return host_is_loopback(host)


def _validate_session_cookie_configuration() -> None:
    """Reject unsafe session-cookie settings outside development/test mode."""
    validate_session_cookie_configuration(
        session_cookie_samesite=SESSION_COOKIE_SAMESITE,
        valid_session_cookie_samesite=VALID_SESSION_COOKIE_SAMESITE,
        is_dev_mode=IS_DEV_MODE,
        session_cookie_secure=SESSION_COOKIE_SECURE,
        host=HOST,
    )


def _validate_admin_allowlist_configuration() -> None:
    """Reject invalid admin IP allowlist entries at startup."""
    validate_admin_allowlist_configuration(ADMIN_ALLOWED_IPS)


def _validate_secret_value(secret_label: str, secret_file, value: str) -> str:
    """Reject blank or suspiciously short persisted auth/bootstrap secrets."""
    return validate_secret_value(secret_label, secret_file, value)


def _validate_bootstrap_users(users: list[dict]) -> None:
    """Reject corrupt active-user records needed for authentication bootstrap."""
    validate_bootstrap_users(users)


def _validate_startup_configuration() -> None:
    """Run lightweight fail-fast validation for critical startup config."""
    validate_startup_configuration(
        session_cookie_samesite=SESSION_COOKIE_SAMESITE,
        valid_session_cookie_samesite=VALID_SESSION_COOKIE_SAMESITE,
        is_dev_mode=IS_DEV_MODE,
        session_cookie_secure=SESSION_COOKIE_SECURE,
        host=HOST,
        admin_allowed_ips=ADMIN_ALLOWED_IPS,
    )


def _validate_missing_bootstrap_credentials(role: str, password: str) -> None:
    """Require explicit non-default bootstrap passwords outside dev/test."""
    validate_missing_bootstrap_credentials(
        role=role,
        password=password,
        is_dev_mode=IS_DEV_MODE,
        dev_default_admin_password=DEV_DEFAULT_ADMIN_PASSWORD,
        dev_default_user_password=DEV_DEFAULT_USER_PASSWORD,
        app_env=APP_ENV,
    )


def _persist_idempotency_store_unlocked() -> None:
    """Persist idempotency cache to disk for restart-safe replay protection."""
    persist_idempotency_cache_unlocked(
        store=IDEMPOTENCY_STORE,
        persistent=IDEMPOTENCY_PERSISTENT,
        data_dir=DATA_DIR,
        store_file=IDEMPOTENCY_STORE_FILE,
        lock_file=IDEMPOTENCY_STORE_LOCK_FILE,
        logger=LOGGER,
    )


def _load_idempotency_store_unlocked() -> None:
    """Load persisted idempotency cache from disk when enabled."""
    load_idempotency_cache_unlocked(
        store=IDEMPOTENCY_STORE,
        persistent=IDEMPOTENCY_PERSISTENT,
        data_dir=DATA_DIR,
        store_file=IDEMPOTENCY_STORE_FILE,
        lock_file=IDEMPOTENCY_STORE_LOCK_FILE,
        logger=LOGGER,
    )


def _prune_idempotency_state_unlocked(now_epoch: float) -> bool:
    """Remove expired and overflow idempotency entries; return True on mutation."""
    return prune_idempotency_cache_unlocked(
        store=IDEMPOTENCY_STORE,
        now_epoch=now_epoch,
        ttl_seconds=IDEMPOTENCY_KEY_TTL_SECONDS,
        max_entries=IDEMPOTENCY_MAX_ENTRIES,
    )


def _idempotency_request_hash() -> str:
    """Build deterministic request fingerprint for idempotency conflict checks."""
    return build_idempotency_request_hash(
        method=request.method,
        path=request.path,
        content_type=request.content_type or '',
        body=request.get_data(cache=True) or b'',
    )


def _idempotency_scope_key(client_ip: str, idempotency_key: str, auth_scope: str) -> str:
    """Return cache key scope for request idempotency lookups."""
    return build_idempotency_scope_key(
        client_ip=client_ip,
        auth_scope=auth_scope,
        method=request.method,
        path=request.path,
        idempotency_key=idempotency_key,
    )


def _hash_auth_value(value: str) -> str:
    """Return deterministic hash for auth binding without storing raw secrets."""
    return hashlib.sha256(value.encode('utf-8')).hexdigest()


def _idempotency_auth_scope(client_ip: str) -> tuple[str, bool]:
    """Return auth scope marker and whether replay is allowed for this request."""
    if request.path.startswith('/api/admin/'):
        if _admin_auth_retry_after(client_ip):
            return 'admin|locked', False
        if not _is_admin_ip_allowed(client_ip):
            return 'admin|blocked', False

        provided_admin_key = request.headers.get('X-Admin-API-Key', '')
        if not secrets.compare_digest(provided_admin_key, ADMIN_API_KEY):
            return 'admin|invalid', False

        return f'admin|{_hash_auth_value(provided_admin_key)}', True

    provided_api_key = request.headers.get('X-API-Key', '')
    if not secrets.compare_digest(provided_api_key, API_KEY):
        return 'api|invalid', False

    return f'api|{_hash_auth_value(provided_api_key)}', True


def _prune_admin_auth_failures_unlocked(ip_address: str, now: float) -> deque[float]:
    """Prune stale admin auth failures for one IP and return the deque."""
    entries = ADMIN_AUTH_FAILURES[ip_address]
    window_start = now - ADMIN_AUTH_WINDOW_SECONDS
    while entries and entries[0] <= window_start:
        entries.popleft()
    if not entries:
        ADMIN_AUTH_FAILURES.pop(ip_address, None)
    return entries


def _admin_auth_retry_after(ip_address: str) -> int:
    """Return lockout retry-after seconds for admin auth, or 0 when allowed."""
    if not ADMIN_AUTH_LOCKOUT_ENABLED:
        return 0

    now = time.monotonic()
    with ADMIN_AUTH_LOCK:
        locked_until = ADMIN_AUTH_LOCKOUT_UNTIL.get(ip_address, 0.0)
        if locked_until <= now:
            ADMIN_AUTH_LOCKOUT_UNTIL.pop(ip_address, None)
            return 0

        return max(1, int(locked_until - now))


def _record_admin_auth_failure(ip_address: str) -> dict[str, int | bool]:
    """Record a failed admin auth attempt and return failure/lockout metadata."""
    if not ADMIN_AUTH_LOCKOUT_ENABLED:
        return {
            'failureCount': 0,
            'lockoutTriggered': False,
            'retryAfterSeconds': 0,
        }

    now = time.monotonic()
    with ADMIN_AUTH_LOCK:
        entries = _prune_admin_auth_failures_unlocked(ip_address, now)
        entries.append(now)
        ADMIN_AUTH_FAILURES[ip_address] = entries
        failure_count = len(entries)

        if failure_count < ADMIN_AUTH_MAX_FAILURES:
            return {
                'failureCount': failure_count,
                'lockoutTriggered': False,
                'retryAfterSeconds': 0,
            }

        ADMIN_AUTH_FAILURES.pop(ip_address, None)
        ADMIN_AUTH_LOCKOUT_UNTIL[ip_address] = now + ADMIN_AUTH_LOCKOUT_SECONDS
        return {
            'failureCount': failure_count,
            'lockoutTriggered': True,
            'retryAfterSeconds': ADMIN_AUTH_LOCKOUT_SECONDS,
        }


def _clear_admin_auth_failures(ip_address: str) -> None:
    """Clear pending admin auth failures for an IP after successful auth."""
    with ADMIN_AUTH_LOCK:
        ADMIN_AUTH_FAILURES.pop(ip_address, None)


def _is_mutating_method(method: str) -> bool:
    """Return True when HTTP method mutates server state."""
    return method in RATE_LIMIT_MUTATING_METHODS


def _json_error_response(
    message: str,
    status_code: int,
    error_code: str,
    **extra_fields,
):
    """Return JSON API error response with stable machine-readable code."""
    payload: dict[str, object] = {
        'error': message,
        'errorCode': error_code,
    }
    payload.update(extra_fields)
    response = jsonify(payload)
    response.status_code = status_code
    return response


def _infer_route_error_contract(message: str) -> tuple[str, dict[str, object]]:
    """Infer stable route-level error code and metadata from a user-facing message."""
    if message == 'Request body must be a JSON object':
        return 'invalid_json_object', {}

    if message == 'Expected array of usage data':
        return 'expected_array_payload', {}

    if message == 'Filament not found':
        return 'filament_not_found', {}

    if message == 'Backup not found':
        return 'backup_not_found', {}

    if message == 'Invalid used weight':
        return 'field_out_of_range', {'field': 'usedWeight'}

    if message == 'Failed to save filament':
        return 'save_filament_failed', {}

    if message == 'Failed to update filament':
        return 'update_filament_failed', {}

    if message == 'Failed to delete filament':
        return 'delete_filament_failed', {}

    if message == 'Failed to update filament usage':
        return 'update_filament_usage_failed', {}

    if message == 'Failed to save filament updates':
        return 'save_filament_updates_failed', {}

    if message == 'Failed to archive filament':
        return 'archive_filament_failed', {}

    if message == 'Failed to unarchive filament':
        return 'unarchive_filament_failed', {}

    if message == 'Failed to archive empty spools':
        return 'auto_archive_failed', {}

    if message.startswith('backup filename '):
        return 'backup_filename_invalid', {}

    if message.startswith('backup integrity check failed'):
        return 'backup_integrity_check_failed', {}

    if (
        message.startswith('invalid backup archive format')
        or message.startswith('backup is missing ')
        or message.startswith('backup metadata.json is invalid')
        or message.startswith('backup filaments.json is not valid ')
    ):
        return 'backup_invalid', {}

    if match := re.fullmatch(r'Missing required field: ([A-Za-z][A-Za-z0-9]*)', message):
        return 'missing_required_field', {'field': match.group(1)}

    if match := re.fullmatch(r'([A-Za-z][A-Za-z0-9]*) is required', message):
        return 'missing_required_field', {'field': match.group(1)}

    if match := re.fullmatch(r'([A-Za-z][A-Za-z0-9]*) exceeds maximum length of (\d+) characters', message):
        return 'field_too_long', {
            'field': match.group(1),
            'maxLength': int(match.group(2)),
        }

    if match := re.fullmatch(r'([A-Za-z][A-Za-z0-9]*) must be a number', message):
        return 'field_must_be_number', {'field': match.group(1)}

    if match := re.fullmatch(r'([A-Za-z][A-Za-z0-9]*) must be an integer', message):
        return 'field_must_be_integer', {'field': match.group(1)}

    if match := re.fullmatch(r'([A-Za-z][A-Za-z0-9]*) must be a boolean', message):
        return 'field_must_be_boolean', {'field': match.group(1)}

    if match := re.fullmatch(r'([A-Za-z][A-Za-z0-9]*) must be between .+', message):
        return 'field_out_of_range', {'field': match.group(1)}

    if match := re.fullmatch(r'([A-Za-z][A-Za-z0-9]*) cannot be negative', message):
        return 'field_must_be_non_negative', {'field': match.group(1)}

    if message.startswith('diameter must be one of'):
        return 'invalid_diameter', {'field': 'diameter'}

    if message.startswith('material must be one of'):
        return 'invalid_material', {'field': 'material'}

    return 'route_error', {}


def _route_error_response(message: str, status_code: int, **extra_fields):
    """Return route-level JSON error response with inferred stable error code."""
    error_code, metadata = _infer_route_error_contract(message)
    metadata.update(extra_fields)
    return _json_error_response(message, status_code, error_code, **metadata)


def _route_error_payload(message: str, **extra_fields) -> dict[str, object]:
    """Return route-level error payload for embedded per-item errors."""
    error_code, metadata = _infer_route_error_contract(message)
    payload: dict[str, object] = {
        'error': message,
        'errorCode': error_code,
    }
    payload.update(metadata)
    payload.update(extra_fields)
    return payload


@app.before_request
def enforce_json_content_type():
    """Reject mutating API requests that provide a non-JSON content type."""
    if request.method == 'OPTIONS' or not _is_mutating_method(request.method):
        return None

    if not request.path.startswith('/api/'):
        return None

    content_type = (request.headers.get('Content-Type', '') or '').strip()
    if not content_type:
        return None

    if request.is_json:
        return None

    abort(415, description='Content-Type must be application/json')


@app.before_request
def enforce_json_accept_header():
    """Reject API requests whose Accept header explicitly excludes JSON."""
    if request.method == 'OPTIONS':
        return None

    if not request.path.startswith('/api/'):
        return None

    accept_header = (request.headers.get('Accept', '') or '').strip()
    if not accept_header:
        return None

    if request.accept_mimetypes.best_match(['application/json']) is not None:
        return None

    abort(406, description='Accept header must allow application/json')


def reset_maintenance_state() -> None:
    """Reset maintenance state to process defaults (used in tests)."""
    with MAINTENANCE_LOCK:
        _apply_maintenance_state_snapshot(
            reset_runtime_maintenance_state(
                default_enabled=MAINTENANCE_MODE_DEFAULT,
                default_reason=MAINTENANCE_DEFAULT_REASON,
                updated_at=datetime.now().isoformat(),
            )
        )


def get_maintenance_state() -> dict[str, str | bool]:
    """Return a snapshot of runtime maintenance mode state."""
    with MAINTENANCE_LOCK:
        return snapshot_maintenance_state(
            enabled=MAINTENANCE_MODE,
            reason=MAINTENANCE_REASON,
            updated_at=MAINTENANCE_UPDATED_AT,
        )


def set_maintenance_state(enabled: bool, reason: str = '') -> dict[str, str | bool]:
    """Update runtime maintenance mode state and return resulting state."""
    with MAINTENANCE_LOCK:
        return _apply_maintenance_state_snapshot(
            set_runtime_maintenance_state(
                current_enabled=MAINTENANCE_MODE,
                current_reason=MAINTENANCE_REASON,
                enabled=enabled,
                reason=reason,
                default_reason=MAINTENANCE_DEFAULT_REASON,
                max_string_length=MAX_STRING_LENGTH,
                updated_at=datetime.now().isoformat(),
            )
        )


def _extract_forwarded_ip(forwarded_header: str) -> str:
    """Extract and validate the first IP from X-Forwarded-For."""
    candidate = (forwarded_header or '').split(',')[0].strip()
    if not candidate:
        return ''

    try:
        return str(ipaddress.ip_address(candidate))
    except ValueError:
        return ''


def _is_admin_ip_allowed(ip_address_str: str) -> bool:
    """Return True when source IP is allowed for admin endpoints."""
    if not ADMIN_ALLOWED_IPS or '*' in ADMIN_ALLOWED_IPS:
        return True

    try:
        client_ip = ipaddress.ip_address(ip_address_str)
    except ValueError:
        return False

    for raw in ADMIN_ALLOWED_IPS:
        value = raw.strip()
        if not value:
            continue

        if value.lower() == 'localhost':
            if client_ip.is_loopback:
                return True
            continue

        try:
            network = ipaddress.ip_network(value, strict=False)
        except ValueError:
            continue

        if client_ip in network:
            return True

    return False


def _client_ip() -> str:
    """Resolve client IP for request logging and throttling."""
    if TRUST_PROXY:
        forwarded = _extract_forwarded_ip(request.headers.get('X-Forwarded-For', ''))
        if forwarded:
            return forwarded
    return request.remote_addr or 'unknown'


def _audit_admin_event(action: str, status: str, details: dict | None = None) -> None:
    """Write admin audit records without interrupting request handling."""
    if not ADMIN_AUDIT_ENABLED:
        return

    try:
        record_admin_event(
            action=action,
            status=status,
            ip_address=_client_ip(),
            path=request.path,
            details=details or {},
        )
    except Exception as exc:
        LOGGER.error('admin_audit_write_failed action=%s error=%s', action, exc)


def _rate_limit_retry_after(scope: str, ip_address: str, max_requests: int) -> int:
    """Return retry-after seconds when request should be throttled, else 0."""
    now = time.monotonic()
    window_start = now - RATE_LIMIT_WINDOW_SECONDS

    with RATE_LIMIT_LOCK:
        entries = RATE_LIMIT_BUCKETS[scope][ip_address]
        while entries and entries[0] <= window_start:
            entries.popleft()

        if len(entries) >= max_requests:
            retry_after = max(1, int(RATE_LIMIT_WINDOW_SECONDS - (now - entries[0])) + 1)
            return retry_after

        entries.append(now)
        return 0


@app.before_request
def enforce_rate_limit():
    """Throttle abusive request rates to protect the API process."""
    if not RATE_LIMIT_ENABLED:
        return None

    if request.method == 'OPTIONS':
        return None

    scope = 'write' if request.method in RATE_LIMIT_MUTATING_METHODS else 'read'
    max_requests = RATE_LIMIT_MAX_WRITE_REQUESTS if scope == 'write' else RATE_LIMIT_MAX_READ_REQUESTS
    ip_address = _client_ip()
    retry_after = _rate_limit_retry_after(scope, ip_address, max_requests)
    if not retry_after:
        return None

    LOGGER.warning(
        'rate_limit_exceeded scope=%s ip=%s method=%s path=%s retry_after=%s',
        scope,
        ip_address,
        request.method,
        request.path,
        retry_after,
    )
    response = _json_error_response(
        'Too many requests',
        429,
        'rate_limit_exceeded',
        scope=scope,
        retryAfterSeconds=retry_after,
    )
    response.headers['Retry-After'] = str(retry_after)
    return response


@app.before_request
def enforce_maintenance_mode():
    """Block non-admin mutating traffic when maintenance mode is enabled."""
    if request.method == 'OPTIONS':
        return None

    if request.path.startswith('/api/admin/'):
        return None

    if not _is_mutating_method(request.method):
        return None

    state = get_maintenance_state()
    if not state['enabled']:
        return None

    LOGGER.warning(
        'maintenance_block method=%s path=%s remote=%s reason=%s',
        request.method,
        request.path,
        _client_ip(),
        state['reason'],
    )
    return _json_error_response(
        'API is in maintenance mode',
        503,
        'maintenance_mode_enabled',
        reason=state['reason'],
    )


@app.before_request
def enforce_idempotency():
    """Replay successful mutating requests when Idempotency-Key is reused."""
    if not IDEMPOTENCY_ENABLED:
        return None

    if request.method == 'OPTIONS' or not _is_mutating_method(request.method):
        return None

    idempotency_key = request.headers.get('Idempotency-Key', '').strip()
    if IDEMPOTENCY_REQUIRED_FOR_WRITE and not idempotency_key:
        return _json_error_response(
            'Missing Idempotency-Key header for mutating request',
            400,
            'idempotency_key_required',
        )

    if not idempotency_key:
        return None

    if len(idempotency_key) < 8:
        return _json_error_response(
            'Idempotency-Key must be at least 8 characters',
            400,
            'idempotency_key_too_short',
        )

    if len(idempotency_key) > IDEMPOTENCY_MAX_KEY_LENGTH:
        return _json_error_response(
            (
                f'Idempotency-Key exceeds maximum length '
                f'of {IDEMPOTENCY_MAX_KEY_LENGTH} characters'
            ),
            400,
            'idempotency_key_too_long',
        )

    if not re.fullmatch(r'[A-Za-z0-9._:-]+', idempotency_key):
        return _json_error_response(
            'Idempotency-Key contains invalid characters',
            400,
            'idempotency_key_invalid',
        )

    client_ip = _client_ip()
    auth_scope, replay_allowed = _idempotency_auth_scope(client_ip)
    cache_key = _idempotency_scope_key(client_ip, idempotency_key, auth_scope)
    request_hash = _idempotency_request_hash()
    now_epoch = time.time()

    if replay_allowed:
        with IDEMPOTENCY_LOCK:
            _load_idempotency_store_unlocked()
            if _prune_idempotency_state_unlocked(now_epoch):
                _persist_idempotency_store_unlocked()

            cached = IDEMPOTENCY_STORE.get(cache_key)
            if cached:
                if str(cached.get('requestHash', '')) != request_hash:
                    return _json_error_response(
                        'Idempotency-Key reuse requires identical request payload',
                        409,
                        'idempotency_key_conflict',
                    )

                if request.path.startswith('/api/admin/'):
                    _audit_admin_event(
                        action='idempotency.replay',
                        status='success',
                        details={'path': request.path, 'method': request.method},
                    )

                response = Response(
                    response=bytes(cached.get('body', b'')),
                    status=int(cached.get('statusCode', 200)),
                    mimetype=str(cached.get('mimetype', 'application/json')),
                )
                response.headers['Idempotency-Replayed'] = 'true'
                response.headers['Idempotency-Key'] = idempotency_key
                return response

    g.idempotency_key = idempotency_key
    g.idempotency_cache_key = cache_key
    g.idempotency_request_hash = request_hash
    g.idempotency_replay_allowed = replay_allowed
    return None


def _load_or_create_api_key() -> str:
    """Load existing API key or generate and persist a new one."""
    return _load_or_create_secret(API_KEY_FILE, API_KEY_LOCK_FILE, 'API key')


def _load_or_create_admin_api_key() -> str:
    """Load existing admin API key or generate and persist a new one."""
    return _load_or_create_secret(ADMIN_API_KEY_FILE, ADMIN_API_KEY_LOCK_FILE, 'Admin API key')


def _load_or_create_session_secret() -> str:
    """Load existing Flask session secret or generate and persist a new one."""
    return _load_or_create_secret(SESSION_SECRET_FILE, SESSION_SECRET_LOCK_FILE, 'Session secret')


def _load_or_create_secret(secret_file, lock_file, secret_label: str) -> str:
    """Load an existing secret from file or generate a new one atomically."""
    DATA_DIR.mkdir(exist_ok=True)
    with FileLock(lock_file, timeout=10):
        if secret_file.exists():
            return _validate_secret_value(
                secret_label,
                secret_file,
                secret_file.read_text(encoding='utf-8'),
            )

        key = secrets.token_urlsafe(32)
        _persist_secret(secret_file, key)
        return key


def _persist_secret(secret_file, value: str) -> None:
    """Write secret files atomically to avoid partial writes."""
    temp_path = secret_file.with_name(f'{secret_file.name}.tmp')
    temp_path.write_text(value, encoding='utf-8')
    temp_path.replace(secret_file)


def _rotate_api_key() -> str:
    """Generate and persist a new API key, replacing the old key."""
    return _rotate_secret(API_KEY_FILE, API_KEY_LOCK_FILE)


def _rotate_admin_api_key() -> str:
    """Generate and persist a new admin API key, replacing the old key."""
    return _rotate_secret(ADMIN_API_KEY_FILE, ADMIN_API_KEY_LOCK_FILE)


def _rotate_secret(secret_file, lock_file) -> str:
    """Generate and persist a replacement secret value."""
    new_value = secrets.token_urlsafe(32)
    with FileLock(lock_file, timeout=10):
        _persist_secret(secret_file, new_value)
    return new_value


SESSION_SECRET = _load_or_create_session_secret()
app.config['SECRET_KEY'] = SESSION_SECRET
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SECURE'] = SESSION_COOKIE_SECURE
app.config['SESSION_COOKIE_SAMESITE'] = SESSION_COOKIE_SAMESITE

_validate_startup_configuration()

API_KEY = _load_or_create_api_key()
ADMIN_API_KEY = _load_or_create_admin_api_key()


def require_api_key(f):
    """Decorator that enforces X-API-Key header on mutating endpoints."""
    @wraps(f)
    def decorated(*args, **kwargs):
        provided = request.headers.get('X-API-Key', '')
        if not secrets.compare_digest(provided, API_KEY):
            LOGGER.warning(
                'auth_failed method=%s path=%s remote=%s',
                request.method,
                request.path,
                _client_ip(),
            )
            return _json_error_response(
                'Invalid or missing API key',
                401,
                'invalid_api_key',
            )
        return f(*args, **kwargs)
    return decorated


def require_admin_api_key(f):
    """Decorator that enforces X-Admin-API-Key header on admin endpoints."""
    @wraps(f)
    def decorated(*args, **kwargs):
        client_ip = _client_ip()

        retry_after = _admin_auth_retry_after(client_ip)
        if retry_after:
            _audit_admin_event(
                action='admin.auth',
                status='locked_out',
                details={'retryAfterSeconds': retry_after},
            )
            LOGGER.warning(
                'admin_auth_locked_out method=%s path=%s remote=%s retry_after=%s',
                request.method,
                request.path,
                client_ip,
                retry_after,
            )
            response = jsonify(
                {
                    'error': 'Admin authentication temporarily locked due to repeated failures',
                    'errorCode': 'admin_auth_locked',
                    'retryAfterSeconds': retry_after,
                }
            )
            response.status_code = 429
            response.headers['Retry-After'] = str(retry_after)
            return response

        if not _is_admin_ip_allowed(client_ip):
            failure = _record_admin_auth_failure(client_ip)
            _audit_admin_event(
                action='admin.auth',
                status='blocked_ip',
                details={
                    'allowlist': ADMIN_ALLOWED_IPS_RAW,
                    'failureCount': failure['failureCount'],
                    'lockoutTriggered': failure['lockoutTriggered'],
                },
            )
            LOGGER.warning(
                'admin_ip_blocked method=%s path=%s remote=%s allowlist=%s failures=%s lockout_triggered=%s',
                request.method,
                request.path,
                client_ip,
                ADMIN_ALLOWED_IPS_RAW,
                failure['failureCount'],
                failure['lockoutTriggered'],
            )
            return _json_error_response(
                'Admin access denied for source IP',
                403,
                'admin_ip_not_allowed',
            )

        provided = request.headers.get('X-Admin-API-Key', '')
        if not secrets.compare_digest(provided, ADMIN_API_KEY):
            failure = _record_admin_auth_failure(client_ip)
            _audit_admin_event(
                action='admin.auth',
                status='invalid_key',
                details={
                    'failureCount': failure['failureCount'],
                    'lockoutTriggered': failure['lockoutTriggered'],
                },
            )
            LOGGER.warning(
                'admin_auth_failed method=%s path=%s remote=%s failures=%s lockout_triggered=%s',
                request.method,
                request.path,
                client_ip,
                failure['failureCount'],
                failure['lockoutTriggered'],
            )
            return _json_error_response(
                'Invalid or missing admin API key',
                401,
                'invalid_admin_api_key',
            )

        _clear_admin_auth_failures(client_ip)
        return f(*args, **kwargs)
    return decorated


def _public_user(user: dict) -> dict[str, object]:
    """Return a safe user projection for API responses."""
    username = str(user.get('username', '') or '')
    default_names = {DEFAULT_ADMIN_USERNAME.lower(), DEFAULT_USER_USERNAME.lower()}
    return {
        'id': user.get('id', ''),
        'username': username,
        'role': user.get('role', 'user'),
        'active': bool(user.get('active', True)),
        'createdAt': user.get('createdAt', ''),
        'usingDefaultCredentials': username.lower() in default_names,
    }


def _load_user_by_username(username: str) -> dict | None:
    """Return active user by username (case-insensitive)."""
    needle = str(username or '').strip().lower()
    if not needle:
        return None

    try:
        users = read_users()
    except WorkflowStorageError as exc:
        LOGGER.error('workflow_users_read_failed error=%s', exc)
        return None

    for user in users:
        if str(user.get('username', '')).strip().lower() == needle and bool(user.get('active', True)):
            return user
    return None


def _load_user_by_id(user_id: str) -> dict | None:
    """Return active user by id."""
    needle = str(user_id or '').strip()
    if not needle:
        return None

    try:
        users = read_users()
    except WorkflowStorageError as exc:
        LOGGER.error('workflow_users_read_failed error=%s', exc)
        return None

    for user in users:
        if str(user.get('id', '')).strip() == needle and bool(user.get('active', True)):
            return user
    return None


def _ensure_default_users() -> None:
    """Seed one admin and one non-admin user if user store is empty."""
    now = datetime.now().isoformat()

    def _seed(users: list[dict]) -> tuple[bool, bool]:
        has_admin = any(str(u.get('role', '')).lower() == 'admin' for u in users)
        has_non_admin = any(str(u.get('role', '')).lower() != 'admin' for u in users)

        if not has_admin:
            _validate_missing_bootstrap_credentials('admin', DEFAULT_ADMIN_PASSWORD)
            users.append(
                {
                    'id': uuid4().hex,
                    'username': DEFAULT_ADMIN_USERNAME,
                    'passwordHash': generate_password_hash(DEFAULT_ADMIN_PASSWORD),
                    'role': 'admin',
                    'active': True,
                    'createdAt': now,
                }
            )

        if not has_non_admin:
            _validate_missing_bootstrap_credentials('user', DEFAULT_USER_PASSWORD)
            users.append(
                {
                    'id': uuid4().hex,
                    'username': DEFAULT_USER_USERNAME,
                    'passwordHash': generate_password_hash(DEFAULT_USER_PASSWORD),
                    'role': 'user',
                    'active': True,
                    'createdAt': now,
                }
            )

        return (not has_admin, not has_non_admin)

    try:
        seeded_admin, seeded_user = mutate_users(_seed)
    except BootstrapConfigurationError:
        raise
    except WorkflowStorageError as exc:
        raise StartupValidationError(f'User bootstrap failed: {exc}') from exc

    current_users = read_users()
    _validate_bootstrap_users(current_users)

    if seeded_admin:
        LOGGER.warning('seeded_default_admin username=%s change_password_immediately=true', DEFAULT_ADMIN_USERNAME)
    if seeded_user:
        LOGGER.warning('seeded_default_user username=%s change_password_immediately=true', DEFAULT_USER_USERNAME)


def _session_user() -> dict | None:
    """Return the authenticated session user or None."""
    user_id = str(session.get('user_id', '') or '').strip()
    if not user_id:
        return None
    return _load_user_by_id(user_id)


def _set_session_auth(user: dict) -> str:
    """Persist user identity in Flask session and return fresh CSRF token."""
    csrf_token = secrets.token_urlsafe(32)
    session['user_id'] = str(user.get('id', ''))
    session['username'] = str(user.get('username', ''))
    session['role'] = str(user.get('role', 'user'))
    session['csrf_token'] = csrf_token
    return csrf_token


def _clear_session_auth() -> None:
    """Clear authentication fields from Flask session."""
    for key in ('user_id', 'username', 'role', 'csrf_token'):
        session.pop(key, None)


def require_session_auth(f):
    """Decorator requiring authenticated Flask session."""
    @wraps(f)
    def decorated(*args, **kwargs):
        user = _session_user()
        if not user:
            return _json_error_response('Authentication required', 401, 'auth_required')

        g.session_user = user
        return f(*args, **kwargs)

    return decorated


def require_admin_session(f):
    """Decorator requiring authenticated admin Flask session."""
    @wraps(f)
    def decorated(*args, **kwargs):
        user = _session_user()
        if not user:
            return _json_error_response('Authentication required', 401, 'auth_required')

        if str(user.get('role', '')).lower() != 'admin':
            return _json_error_response('Admin role required', 403, 'admin_role_required')

        g.session_user = user
        return f(*args, **kwargs)

    return decorated


def _workflow_failure_response(message: str, exc: Exception):
    """Return a stable storage error response for workflow storage failures."""
    LOGGER.error('workflow_storage_failed path=%s error=%s', request.path, exc)
    return _json_error_response(message, 500, 'workflow_storage_unavailable')


def _filament_snapshot(raw: dict) -> dict[str, object]:
    """Return a compact snapshot for request audit records."""
    return {
        'id': raw.get('id'),
        'brand': raw.get('brand'),
        'material': raw.get('material'),
        'color': raw.get('color'),
        'weight': raw.get('weight'),
        'remainingWeight': raw.get('remainingWeight'),
        'archived': bool(raw.get('archived', False)),
        'deleted': bool(raw.get('deleted', False)),
    }


def _create_pending_change_request(payload: dict, requester: dict) -> tuple[dict | None, str | None, int]:
    """Validate and stage a sensitive change request for admin approval."""
    action = str(payload.get('action', '') or '').strip()
    if action not in SENSITIVE_REQUEST_ACTIONS:
        return None, 'Invalid or missing action', 400

    filament_id = str(payload.get('filamentId', '') or '').strip()
    if not filament_id:
        return None, 'filamentId is required', 400

    reason = str(payload.get('reason', '') or '').strip()
    if len(reason) > MAX_STRING_LENGTH:
        return None, f'reason exceeds maximum length of {MAX_STRING_LENGTH} characters', 400

    filaments, error_response = _read_filaments_or_error_response()
    if error_response:
        body = error_response.get_json(silent=True) or {'error': 'Filament storage is unavailable'}
        return None, str(body.get('error', 'Filament storage is unavailable')), 500

    target = next((f for f in filaments if f.get('id') == filament_id), None)
    if target is None:
        return None, 'Filament not found', 404

    if bool(target.get('deleted', False)):
        return None, 'Filament is already deleted', 409

    old_value = _filament_snapshot(target)
    new_value: dict[str, object]

    if action == 'archive_item':
        if bool(target.get('archived', False)):
            return None, 'Filament is already archived', 409
        new_value = {'archived': True}
    elif action == 'delete_item':
        new_value = {'deleted': True, 'archived': True}
    elif action == 'mark_consumed':
        new_value = {'remainingWeight': 0.0, 'archived': True}
    elif action == 'edit_quantity':
        raw_new = payload.get('newRemainingWeight')
        try:
            new_remaining = float(raw_new)
        except (TypeError, ValueError):
            return None, 'newRemainingWeight must be a number', 400
        if new_remaining < 0 or new_remaining > 100_000:
            return None, 'newRemainingWeight must be between 0 and 100,000g', 400
        new_value = {
            'remainingWeight': new_remaining,
            'archived': bool(target.get('archived', False)) or new_remaining <= 0,
        }
    else:
        raw_delta = payload.get('correctionDelta')
        try:
            delta = float(raw_delta)
        except (TypeError, ValueError):
            return None, 'correctionDelta must be a number', 400

        corrected = max(0.0, min(float(target.get('remainingWeight', 0) or 0) + delta, 100_000.0))
        new_value = {
            'remainingWeight': corrected,
            'correctionDelta': delta,
            'archived': bool(target.get('archived', False)) or corrected <= 0,
        }

    request_record = {
        'id': uuid4().hex,
        'requester': str(requester.get('username', '')),
        'action': action,
        'targetItem': filament_id,
        'oldValue': old_value,
        'newValue': new_value,
        'reason': reason,
        'requestedAt': datetime.now().isoformat(),
        'status': 'pending',
        'reviewedBy': '',
        'reviewedAt': '',
    }

    try:
        mutate_change_requests(lambda requests_list: requests_list.append(request_record))
    except WorkflowStorageError as exc:
        return None, str(exc), 500

    _audit_admin_event(
        'workflow_request_created',
        'success',
        {
            'requestId': request_record['id'],
            'action': action,
            'filamentId': filament_id,
            'requester': str(requester.get('username', '')),
        },
    )
    return request_record, None, 201


def _apply_change_request(request_record: dict) -> dict:
    """Apply approved request to real inventory and return updated filament."""
    action = str(request_record.get('action', ''))
    target_id = str(request_record.get('targetItem', ''))
    new_value = request_record.get('newValue', {})
    if not isinstance(new_value, dict):
        new_value = {}

    def _mutation(filaments):
        filament_index = next((i for i, f in enumerate(filaments) if f.get('id') == target_id), None)
        if filament_index is None:
            raise _FilamentNotFound(target_id)

        fil = Filament.from_dict(filaments[filament_index])

        if action == 'archive_item':
            fil.archive()
        elif action == 'delete_item':
            fil.soft_delete()
        elif action in ('edit_quantity', 'stock_correction'):
            fil.remainingWeight = float(new_value.get('remainingWeight', fil.remainingWeight))
            if fil.remainingWeight <= 0:
                fil.archive()
            else:
                fil.updatedAt = datetime.now().isoformat()
        elif action == 'mark_consumed':
            fil.remainingWeight = 0.0
            fil.archive()
            fil.updatedAt = datetime.now().isoformat()
        else:
            raise ValueError('unsupported change action')

        payload = fil.to_dict()
        filaments[filament_index] = payload
        return payload

    return mutate_filaments(_mutation)


@app.before_request
def enforce_session_csrf():
    """Require CSRF token for mutating requests executed with session auth."""
    if request.method == 'OPTIONS' or not _is_mutating_method(request.method):
        return None

    if not request.path.startswith('/api/'):
        return None

    if request.path == '/api/auth/login':
        return None

    session_user_id = str(session.get('user_id', '') or '').strip()
    if not session_user_id:
        return None

    expected = str(session.get('csrf_token', '') or '')
    provided = str(request.headers.get('X-CSRF-Token', '') or '')
    if not expected or not provided or not secrets.compare_digest(expected, provided):
        return _json_error_response('Invalid or missing CSRF token', 403, 'invalid_csrf_token')

    return None


@app.after_request
def add_cors_headers(response):
    """Add CORS and response hardening headers to every response."""
    origin = request.headers.get('Origin', '')

    if ALLOW_ALL_ORIGINS:
        response.headers['Access-Control-Allow-Origin'] = '*'
    elif origin and origin in ALLOWED_ORIGINS:
        response.headers['Access-Control-Allow-Origin'] = origin
        response.headers['Vary'] = 'Origin'

    response.headers['Access-Control-Allow-Headers'] = 'Content-Type, X-API-Key, X-Admin-API-Key, Idempotency-Key, X-CSRF-Token'
    response.headers['Access-Control-Allow-Methods'] = 'GET, POST, PUT, DELETE, OPTIONS'
    response.headers['Access-Control-Max-Age'] = '600'
    response.headers['Access-Control-Allow-Credentials'] = 'true'

    if SECURITY_HEADERS_ENABLED:
        response.headers.setdefault('X-Content-Type-Options', 'nosniff')
        response.headers.setdefault('X-Frame-Options', 'DENY')
        response.headers.setdefault('Referrer-Policy', 'no-referrer')
        response.headers.setdefault('Permissions-Policy', SECURITY_PERMISSIONS_POLICY)

    if request.path.startswith('/api/admin/'):
        # Admin responses can include privileged metadata, so avoid client/proxy caching.
        response.headers['Cache-Control'] = ADMIN_NO_STORE_CACHE_CONTROL
        response.headers['Pragma'] = 'no-cache'
        response.headers['Expires'] = '0'

    idempotency_key = getattr(g, 'idempotency_key', '')
    cache_key = getattr(g, 'idempotency_cache_key', '')
    request_hash = getattr(g, 'idempotency_request_hash', '')
    replay_allowed = bool(getattr(g, 'idempotency_replay_allowed', False))
    if idempotency_key:
        response.headers['Idempotency-Key'] = idempotency_key

    if (
        IDEMPOTENCY_ENABLED
        and _is_mutating_method(request.method)
        and cache_key
        and request_hash
        and replay_allowed
        and 200 <= response.status_code < 300
    ):
        with IDEMPOTENCY_LOCK:
            now_epoch = time.time()
            _load_idempotency_store_unlocked()
            _prune_idempotency_state_unlocked(now_epoch)
            IDEMPOTENCY_STORE[cache_key] = {
                'storedAtEpoch': now_epoch,
                'requestHash': request_hash,
                'statusCode': response.status_code,
                'mimetype': response.mimetype or 'application/json',
                'body': response.get_data(),
            }
            _persist_idempotency_store_unlocked()

    # Lightweight request access log for API observability.
    LOGGER.info(
        'request method=%s path=%s status=%s remote=%s',
        request.method,
        request.path,
        response.status_code,
        _client_ip(),
    )

    return response


def validate_filament_payload(data: dict, partial: bool = False) -> str | None:
    """Validate filament input data. Returns an error message or None."""
    if not isinstance(data, dict):
        return 'Request body must be a JSON object'

    if not partial:
        for field in ('brand', 'material', 'color', 'weight'):
            if not data.get(field):
                return f"Missing required field: {field}"

    if 'brands' in data and not isinstance(data['brands'], list):
        return 'brands must be a list of strings'

    if 'colors' in data and not isinstance(data['colors'], list):
        return 'colors must be a list of strings'

    for brand in parse_brand_values(data.get('brand'), data.get('brands')):
        if len(brand) > MAX_STRING_LENGTH:
            return f"brand exceeds maximum length of {MAX_STRING_LENGTH} characters"

    for color in parse_color_values(data.get('color'), data.get('colors')):
        if len(color) > MAX_STRING_LENGTH:
            return f"color exceeds maximum length of {MAX_STRING_LENGTH} characters"

    # String length limits
    for field in ('material', 'color', 'notes', 'purchaseDate'):
        value = data.get(field)
        if value is not None and len(str(value)) > MAX_STRING_LENGTH:
            return f"{field} exceeds maximum length of {MAX_STRING_LENGTH} characters"

    # Numeric range checks
    if 'weight' in data:
        try:
            w = float(data['weight'])
            if w <= 0 or w > 100_000:
                return 'weight must be between 0 and 100,000g'
        except (TypeError, ValueError):
            return 'weight must be a number'

    if 'remainingWeight' in data:
        try:
            rw = float(data['remainingWeight'])
            if rw < 0 or rw > 100_000:
                return 'remainingWeight must be between 0 and 100,000g'
        except (TypeError, ValueError):
            return 'remainingWeight must be a number'

    if 'diameter' in data:
        try:
            d = float(data['diameter'])
            if d not in VALID_DIAMETERS:
                return f'diameter must be one of {VALID_DIAMETERS}'
        except (TypeError, ValueError):
            return 'diameter must be a number'

    if 'cost' in data:
        try:
            c = float(data['cost'])
            if c < 0:
                return 'cost cannot be negative'
        except (TypeError, ValueError):
            return 'cost must be a number'

    material = data.get('material')
    if material and material not in VALID_MATERIALS:
        return f'material must be one of {VALID_MATERIALS}'

    return None


def _filament_brand_values(filament: dict) -> list[str]:
    """Return the canonical brand list for a bundle-style filament record."""
    return parse_brand_values(filament.get('brand'), filament.get('brands'))


def _brand_matches_bundle(filament: dict, brand_query: str) -> bool:
    """Match brand filters against any brand attached to a bundle record."""
    query = str(brand_query or '').strip().lower()
    if not query:
        return True

    return any(query in brand.lower() for brand in _filament_brand_values(filament))


def _find_bundle_by_material_color(
    filaments: list[dict],
    material: str,
    color: str,
    include_deleted: bool = False,
) -> dict | None:
    """Find the canonical record for one material/color key."""
    bundle_key = filament_bundle_key(material, color)

    for filament in filaments:
        if not include_deleted and filament.get('deleted', False):
            continue
        if filament_bundle_key(filament.get('material'), filament.get('color')) == bundle_key:
            return filament

    return None


def _find_filament_by_id(
    filaments: list[dict],
    filament_id: str,
    include_deleted: bool = False,
) -> dict | None:
    """Return one filament row by its persisted id."""
    target_id = str(filament_id or '')
    if not target_id:
        return None

    for filament in filaments:
        if not include_deleted and filament.get('deleted', False):
            continue
        if str(filament.get('id', '') or '') == target_id:
            return filament

    return None


SPLIT_TOTAL_TOLERANCE = 0.05


def _split_total_matches(actual: float, expected: float) -> bool:
    """Allow small decimal drift when validating split preview totals."""
    return abs(actual - expected) <= SPLIT_TOTAL_TOLERANCE


def _validate_split_items(source_record: dict, payload: dict) -> list[dict]:
    """Validate one split request and return canonical child filament payloads."""
    source_filament = Filament.from_dict(source_record)
    source_colors = parse_color_values(source_record.get('color'), source_record.get('colors'))
    if len(source_colors) <= 1:
        raise ValueError('Filament does not contain multiple colors to split')

    raw_items = payload.get('items')
    if not isinstance(raw_items, list) or not raw_items:
        raise ValueError('items must be a non-empty list')

    if len(raw_items) != len(source_colors):
        raise ValueError('items count must match the number of unique colors in the source filament')

    expected_colors = {color.casefold(): color for color in source_colors}
    split_items: list[dict] = []

    for item in raw_items:
        if not isinstance(item, dict):
            raise ValueError('each split item must be a JSON object')

        colors = parse_color_values(item.get('color'), item.get('colors'))
        if len(colors) != 1:
            raise ValueError('each split item must contain exactly one color')
        color = colors[0]
        color_key = color.casefold()
        if color_key not in expected_colors:
            raise ValueError('split colors must match the original filament colors')

        try:
            weight = float(item.get('weight', 0))
            remaining_weight = float(item.get('remainingWeight', 0))
            diameter = float(item.get('diameter', source_filament.diameter))
            cost = float(item.get('cost', source_filament.cost))
        except (TypeError, ValueError) as exc:
            raise ValueError('split weights, diameter, and cost must be numeric') from exc

        if weight < 0 or weight > 100_000:
            raise ValueError('weight must be between 0 and 100,000g')
        if remaining_weight < 0 or remaining_weight > 100_000:
            raise ValueError('remainingWeight must be between 0 and 100,000g')
        if remaining_weight - weight > 1e-9:
            raise ValueError('remainingWeight cannot exceed weight')

        brand_values = parse_brand_values(item.get('brand'), item.get('brands'))
        brand = ', '.join(brand_values) if brand_values else source_filament.brand
        material = str(item.get('material', source_filament.material) or source_filament.material)
        if material != source_filament.material:
            raise ValueError('split items must keep the original material')

        split_item = {
            'brand': brand,
            'material': material,
            'color': expected_colors[color_key],
            'weight': weight,
            'remainingWeight': remaining_weight,
            'diameter': diameter,
            'purchaseDate': str(item.get('purchaseDate', source_filament.purchaseDate) or source_filament.purchaseDate),
            'cost': cost,
            'notes': str(item.get('notes', source_filament.notes) or source_filament.notes),
        }
        error = validate_filament_payload(split_item)
        if error:
            raise ValueError(error)

        split_items.append(split_item)

    split_color_keys = {item['color'].casefold() for item in split_items}
    if split_color_keys != set(expected_colors):
        raise ValueError('split items must cover every original color exactly once')

    total_weight = sum(float(item['weight']) for item in split_items)
    total_remaining = sum(float(item['remainingWeight']) for item in split_items)
    total_cost = sum(float(item['cost']) for item in split_items)

    if not _split_total_matches(total_weight, float(source_filament.weight)):
        raise ValueError('split original weights must sum to the original total weight')
    if not _split_total_matches(total_remaining, float(source_filament.remainingWeight)):
        raise ValueError('split remaining weights must sum to the original remaining total')
    if not _split_total_matches(total_cost, float(source_filament.cost)):
        raise ValueError('split costs must sum to the original total cost')

    return split_items


class _FilamentNotFound(Exception):
    """Raised internally when a filament id is not present in storage."""


def _storage_failure_response(message: str, exc: Exception):
    """Map storage-layer failures to stable route-level error responses."""
    LOGGER.error('storage_operation_failed path=%s error=%s', request.path, exc)
    return _route_error_response(message, 500)


def _storage_read_failure_response(exc: Exception):
    """Return a deterministic storage error for read-only endpoints."""
    LOGGER.error('storage_read_failed path=%s error=%s', request.path, exc)
    return _json_error_response('Filament storage is unavailable', 500, 'storage_unavailable')


def _read_filaments_or_error_response():
    """Read filaments and return a storage response on failure."""
    try:
        return read_filaments(), None
    except StorageError as exc:
        return [], _storage_read_failure_response(exc)


# Ensure data directory and file exist
ensure_data_file()
ensure_workflow_files()
_ensure_default_users()


# Routes
@app.route('/')
def index():
    """Simple health endpoint for quick checks"""
    return jsonify({
        'status': 'ok',
        'message': '3D Filament Inventory API running',
        'endpoints': {
            'filaments': '/api/filaments',
            'search': '/api/filaments/search',
            'usage': '/api/filaments/<id>/use'
        }
    })


# Session Auth Routes
@app.route('/api/auth/login', methods=['POST'])
def login():
    """Authenticate user credentials and issue session + CSRF token."""
    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return _route_error_response('Request body must be a JSON object', 400)

    username = str(payload.get('username', '') or '').strip()
    password = str(payload.get('password', '') or '')
    if not username or not password:
        return _route_error_response('username and password are required', 400)

    user = _load_user_by_username(username)
    if not user:
        return _json_error_response('Invalid username or password', 401, 'invalid_credentials')

    stored_hash = str(user.get('passwordHash', '') or '')
    if not stored_hash or not check_password_hash(stored_hash, password):
        return _json_error_response('Invalid username or password', 401, 'invalid_credentials')

    csrf_token = _set_session_auth(user)
    return jsonify(
        {
            'success': True,
            'user': _public_user(user),
            'csrfToken': csrf_token,
        }
    )


@app.route('/api/auth/logout', methods=['POST'])
@require_session_auth
def logout():
    """Clear the authenticated session."""
    _clear_session_auth()
    return jsonify({'success': True})


@app.route('/api/auth/me', methods=['GET'])
def auth_me():
    """Return current session user, if authenticated."""
    user = _session_user()
    if not user:
        return _json_error_response('Authentication required', 401, 'auth_required')

    csrf_token = str(session.get('csrf_token', '') or '')
    if not csrf_token:
        csrf_token = _set_session_auth(user)

    return jsonify({'user': _public_user(user), 'csrfToken': csrf_token})


@app.route('/api/requests', methods=['POST'])
@require_session_auth
def propose_change_request():
    """Create a pending sensitive change request for admin review."""
    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return _route_error_response('Request body must be a JSON object', 400)

    request_record, error, status_code = _create_pending_change_request(payload, g.session_user)
    if error:
        if status_code >= 500:
            return _json_error_response('Failed to create change request', 500, 'workflow_storage_unavailable')
        return _route_error_response(error, status_code)

    return jsonify({'success': True, 'request': request_record}), 201


@app.route('/api/requests', methods=['GET'])
@require_session_auth
def list_my_change_requests():
    """List change requests visible to the authenticated user."""
    status_filter = str(request.args.get('status', '') or '').strip().lower()
    valid_status = {'pending', 'approved', 'rejected'}
    if status_filter and status_filter not in valid_status:
        return _route_error_response('status must be one of pending, approved, rejected', 400)

    user = g.session_user
    username = str(user.get('username', ''))
    role = str(user.get('role', 'user')).lower()

    try:
        requests_list = read_change_requests()
    except WorkflowStorageError as exc:
        return _workflow_failure_response('Failed to read change requests', exc)

    if role != 'admin':
        requests_list = [row for row in requests_list if str(row.get('requester', '')) == username]

    if status_filter:
        requests_list = [row for row in requests_list if str(row.get('status', '')) == status_filter]

    requests_list.sort(key=lambda row: str(row.get('requestedAt', '')), reverse=True)
    return jsonify({'requests': requests_list, 'count': len(requests_list)})


@app.route('/api/admin/requests', methods=['GET'])
@require_admin_session
def list_pending_change_requests_admin():
    """Admin endpoint to list queued change requests."""
    status_filter = str(request.args.get('status', 'pending') or 'pending').strip().lower()
    valid_status = {'pending', 'approved', 'rejected', 'all'}
    if status_filter not in valid_status:
        return _route_error_response('status must be one of pending, approved, rejected, all', 400)

    try:
        requests_list = read_change_requests()
    except WorkflowStorageError as exc:
        return _workflow_failure_response('Failed to read change requests', exc)

    if status_filter != 'all':
        requests_list = [row for row in requests_list if str(row.get('status', '')) == status_filter]

    requests_list.sort(key=lambda row: str(row.get('requestedAt', '')), reverse=True)
    return jsonify({'requests': requests_list, 'count': len(requests_list)})


@app.route('/api/admin/requests/<request_id>/approve', methods=['POST'])
@require_admin_session
def approve_change_request(request_id):
    """Approve a pending request and apply it to the real inventory."""
    payload = request.get_json(silent=True) or {}
    if payload and not isinstance(payload, dict):
        return _route_error_response('Request body must be a JSON object', 400)

    review_note = str(payload.get('reviewNote', '') or '').strip() if isinstance(payload, dict) else ''
    if len(review_note) > MAX_STRING_LENGTH:
        return _route_error_response(f'reviewNote exceeds maximum length of {MAX_STRING_LENGTH} characters', 400)

    try:
        requests_list = read_change_requests()
    except WorkflowStorageError as exc:
        return _workflow_failure_response('Failed to read change requests', exc)

    request_record = next((row for row in requests_list if str(row.get('id', '')) == request_id), None)
    if request_record is None:
        return _route_error_response('Change request not found', 404)

    if str(request_record.get('status', '')) != 'pending':
        return _route_error_response('Change request is already reviewed', 409)

    try:
        applied_filament = _apply_change_request(request_record)
    except _FilamentNotFound:
        return _route_error_response('Filament not found', 404)
    except StorageError as exc:
        return _storage_failure_response('Failed to apply approved change', exc)
    except ValueError as exc:
        return _route_error_response(str(exc), 400)

    reviewed_by = str(g.session_user.get('username', ''))
    reviewed_at = datetime.now().isoformat()

    def _approve_mutation(requests_rows: list[dict]) -> dict:
        for row in requests_rows:
            if str(row.get('id', '')) != request_id:
                continue
            if str(row.get('status', '')) != 'pending':
                raise ValueError('Change request is already reviewed')

            row['status'] = 'approved'
            row['reviewedBy'] = reviewed_by
            row['reviewedAt'] = reviewed_at
            row['reviewNote'] = review_note
            row['appliedValue'] = _filament_snapshot(applied_filament)
            return row

        raise KeyError('request_not_found')

    try:
        updated_request = mutate_change_requests(_approve_mutation)
    except WorkflowStorageError as exc:
        return _workflow_failure_response('Failed to update change request status', exc)
    except ValueError as exc:
        return _route_error_response(str(exc), 409)
    except KeyError:
        return _route_error_response('Change request not found', 404)

    _audit_admin_event(
        'workflow_request_approved',
        'success',
        {
            'requestId': request_id,
            'action': request_record.get('action', ''),
            'filamentId': request_record.get('targetItem', ''),
            'requester': request_record.get('requester', ''),
            'reviewedBy': reviewed_by,
            'reviewNote': review_note,
        },
    )
    return jsonify({'success': True, 'request': updated_request, 'appliedFilament': applied_filament})


@app.route('/api/admin/requests/<request_id>/reject', methods=['POST'])
@require_admin_session
def reject_change_request(request_id):
    """Reject a pending request without mutating inventory."""
    payload = request.get_json(silent=True) or {}
    if payload and not isinstance(payload, dict):
        return _route_error_response('Request body must be a JSON object', 400)

    review_note = str(payload.get('reviewNote', '') or '').strip() if isinstance(payload, dict) else ''
    if len(review_note) > MAX_STRING_LENGTH:
        return _route_error_response(f'reviewNote exceeds maximum length of {MAX_STRING_LENGTH} characters', 400)

    reviewed_by = str(g.session_user.get('username', ''))
    reviewed_at = datetime.now().isoformat()

    def _reject_mutation(requests_rows: list[dict]) -> dict:
        for row in requests_rows:
            if str(row.get('id', '')) != request_id:
                continue
            if str(row.get('status', '')) != 'pending':
                raise ValueError('Change request is already reviewed')

            row['status'] = 'rejected'
            row['reviewedBy'] = reviewed_by
            row['reviewedAt'] = reviewed_at
            row['reviewNote'] = review_note
            return row

        raise KeyError('request_not_found')

    try:
        updated_request = mutate_change_requests(_reject_mutation)
    except WorkflowStorageError as exc:
        return _workflow_failure_response('Failed to update change request status', exc)
    except ValueError as exc:
        return _route_error_response(str(exc), 409)
    except KeyError:
        return _route_error_response('Change request not found', 404)

    _audit_admin_event(
        'workflow_request_rejected',
        'success',
        {
            'requestId': request_id,
            'action': updated_request.get('action', ''),
            'filamentId': updated_request.get('targetItem', ''),
            'requester': updated_request.get('requester', ''),
            'reviewedBy': reviewed_by,
            'reviewNote': review_note,
        },
    )
    return jsonify({'success': True, 'request': updated_request})


# ---------------------------------------------------------------------------
# User management (admin-only)
# ---------------------------------------------------------------------------

_VALID_ROLES = frozenset({'admin', 'user'})
_MIN_PASSWORD_LENGTH = 8


@app.route('/api/admin/users', methods=['GET'])
@require_admin_session
def list_users():
    """Return all user accounts (passwords excluded)."""
    try:
        users = read_users()
    except WorkflowStorageError as exc:
        return _workflow_failure_response('Failed to read users', exc)

    return jsonify({'users': [_public_user(u) for u in users], 'count': len(users)})


@app.route('/api/admin/users', methods=['POST'])
@require_admin_session
def create_user():
    """Create a new user account."""
    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return _route_error_response('Request body must be a JSON object', 400)

    username = str(payload.get('username', '') or '').strip()
    password = str(payload.get('password', '') or '')
    role = str(payload.get('role', 'user') or 'user').strip().lower()

    if not username:
        return _route_error_response('username is required', 400)
    if len(username) > MAX_STRING_LENGTH:
        return _route_error_response(f'username exceeds maximum length of {MAX_STRING_LENGTH} characters', 400)
    if not re.match(r'^[A-Za-z0-9_\-\.]{1,200}$', username):
        return _route_error_response(
            'username may only contain letters, numbers, underscores, hyphens, and dots', 400
        )
    if not password:
        return _route_error_response('password is required', 400)
    if len(password) < _MIN_PASSWORD_LENGTH:
        return _route_error_response(
            f'password must be at least {_MIN_PASSWORD_LENGTH} characters', 400
        )
    if role not in _VALID_ROLES:
        return _route_error_response(f'role must be one of: {", ".join(sorted(_VALID_ROLES))}', 400)

    now = datetime.now().isoformat()
    new_user: dict = {
        'id': uuid4().hex,
        'username': username,
        'passwordHash': generate_password_hash(password),
        'role': role,
        'active': True,
        'createdAt': now,
    }

    def _create(users: list[dict]) -> dict:
        if any(str(u.get('username', '')).lower() == username.lower() for u in users):
            raise ValueError('username_taken')
        users.append(new_user)
        return new_user

    try:
        created = mutate_users(_create)
    except WorkflowStorageError as exc:
        return _workflow_failure_response('Failed to create user', exc)
    except ValueError:
        return _route_error_response('Username is already taken', 409)

    _audit_admin_event(
        'user_created',
        'success',
        {
            'newUserId': created['id'],
            'newUsername': username,
            'role': role,
            'createdBy': str(g.session_user.get('username', '')),
        },
    )
    return jsonify({'success': True, 'user': _public_user(created)}), 201


@app.route('/api/admin/users/<user_id>/deactivate', methods=['POST'])
@require_admin_session
def deactivate_user(user_id):
    """Deactivate a user account (prevents login; does not delete)."""
    if str(g.session_user.get('id', '')) == user_id:
        return _route_error_response('You cannot deactivate your own account', 400)

    def _deactivate(users: list[dict]) -> dict:
        for u in users:
            if str(u.get('id', '')) == user_id:
                if not bool(u.get('active', True)):
                    raise ValueError('already_inactive')
                u['active'] = False
                return u
        raise KeyError('user_not_found')

    try:
        updated = mutate_users(_deactivate)
    except WorkflowStorageError as exc:
        return _workflow_failure_response('Failed to deactivate user', exc)
    except ValueError:
        return _route_error_response('User is already inactive', 409)
    except KeyError:
        return _route_error_response('User not found', 404)

    _audit_admin_event(
        'user_deactivated',
        'success',
        {
            'targetUserId': user_id,
            'targetUsername': str(updated.get('username', '')),
            'deactivatedBy': str(g.session_user.get('username', '')),
        },
    )
    return jsonify({'success': True, 'user': _public_user(updated)})


@app.route('/api/admin/users/<user_id>/activate', methods=['POST'])
@require_admin_session
def activate_user(user_id):
    """Re-activate a previously deactivated user account."""
    def _activate(users: list[dict]) -> dict:
        for u in users:
            if str(u.get('id', '')) == user_id:
                if bool(u.get('active', True)):
                    raise ValueError('already_active')
                u['active'] = True
                return u
        raise KeyError('user_not_found')

    try:
        updated = mutate_users(_activate)
    except WorkflowStorageError as exc:
        return _workflow_failure_response('Failed to activate user', exc)
    except ValueError:
        return _route_error_response('User is already active', 409)
    except KeyError:
        return _route_error_response('User not found', 404)

    _audit_admin_event(
        'user_activated',
        'success',
        {
            'targetUserId': user_id,
            'targetUsername': str(updated.get('username', '')),
            'activatedBy': str(g.session_user.get('username', '')),
        },
    )
    return jsonify({'success': True, 'user': _public_user(updated)})


@app.route('/api/admin/users/<user_id>/password', methods=['POST'])
@require_admin_session
def reset_user_password(user_id):
    """Reset any user's password (admin only)."""
    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return _route_error_response('Request body must be a JSON object', 400)

    new_password = str(payload.get('newPassword', '') or '')
    if not new_password:
        return _route_error_response('newPassword is required', 400)
    if len(new_password) < _MIN_PASSWORD_LENGTH:
        return _route_error_response(
            f'newPassword must be at least {_MIN_PASSWORD_LENGTH} characters', 400
        )

    def _reset(users: list[dict]) -> dict:
        for u in users:
            if str(u.get('id', '')) == user_id:
                u['passwordHash'] = generate_password_hash(new_password)
                return u
        raise KeyError('user_not_found')

    try:
        updated = mutate_users(_reset)
    except WorkflowStorageError as exc:
        return _workflow_failure_response('Failed to reset password', exc)
    except KeyError:
        return _route_error_response('User not found', 404)

    _audit_admin_event(
        'user_password_reset',
        'success',
        {
            'targetUserId': user_id,
            'targetUsername': str(updated.get('username', '')),
            'resetBy': str(g.session_user.get('username', '')),
        },
    )
    return jsonify({'success': True, 'user': _public_user(updated)})


# API Routes
@app.route('/api/filaments', methods=['GET'])
def get_filaments():
    """Get all filaments (active by default, use ?include_archived=true to get all)"""
    filaments, error_response = _read_filaments_or_error_response()
    if error_response:
        return error_response

    include_deleted = request.args.get('include_deleted', 'false').lower() == 'true'
    include_archived = request.args.get('include_archived', 'false').lower() == 'true'

    if not include_deleted:
        filaments = [f for f in filaments if not f.get('deleted', False)]

    if not include_archived:
        filaments = [f for f in filaments if not f.get('archived', False)]

    return jsonify(filaments)


@app.route('/api/filaments', methods=['POST'])
@require_session_auth
def add_filament():
    """Add a new filament"""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return _route_error_response('Request body must be a JSON object', 400)

    error = validate_filament_payload(data)
    if error:
        return _route_error_response(error, 400)

    new_filament = Filament.create_new(
        brand=data.get('brand', ''),
        material=data.get('material', ''),
        color=data.get('color', ''),
        weight=float(data.get('weight', 0)),
        remaining_weight=float(data.get('remainingWeight', data.get('weight', 0))),
        diameter=float(data.get('diameter', 1.75)),
        purchase_date=data.get('purchaseDate', ''),
        cost=float(data.get('cost', 0)),
        notes=data.get('notes', ''),
    )
    

    try:
        mutate_filaments(lambda filaments: filaments.append(new_filament.to_dict()))
        created_filament = _find_filament_by_id(read_filaments(), new_filament.id)
    except StorageError as exc:
        return _storage_failure_response('Failed to save filament', exc)

    return jsonify(created_filament or new_filament.to_dict()), 201


@app.route('/api/filaments/<filament_id>', methods=['PUT'])
@require_session_auth
def update_filament(filament_id):
    """Update an existing filament"""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return _route_error_response('Request body must be a JSON object', 400)

    error = validate_filament_payload(data, partial=True)
    if error:
        return _route_error_response(error, 400)

    session_role = str(g.session_user.get('role', 'user')).lower()

    def _update_mutation(filaments):
        filament_index = next((i for i, f in enumerate(filaments) if f['id'] == filament_id), None)
        if filament_index is None:
            raise _FilamentNotFound(filament_id)

        fil = Filament.from_dict(filaments[filament_index])
        requested_remaining = float(data.get('remainingWeight', fil.remainingWeight))
        if abs(requested_remaining - float(fil.remainingWeight)) > 1e-9 and session_role != 'admin':
            raise PermissionError('remainingWeight changes require admin approval')

        fil.brand = data.get('brand', fil.brand)
        fil.material = data.get('material', fil.material)
        fil.color = data.get('color', fil.color)
        fil.weight = float(data.get('weight', fil.weight))
        fil.remainingWeight = requested_remaining
        fil.diameter = float(data.get('diameter', fil.diameter))
        fil.purchaseDate = data.get('purchaseDate', fil.purchaseDate)
        fil.cost = float(data.get('cost', fil.cost))
        fil.notes = data.get('notes', fil.notes)

        if 'brand' in data or 'brands' in data:
            fil.brands = parse_brand_values(data.get('brand', ''), data.get('brands'))
        else:
            fil.brands = parse_brand_values(fil.brand, fil.brands)
        fil.brand = ', '.join(fil.brands)

        if 'color' in data or 'colors' in data:
            fil.colors = parse_color_values(data.get('color', ''), data.get('colors'))
        else:
            fil.colors = parse_color_values(fil.color, fil.colors)
        fil.color = build_color_summary(fil.colors)
        fil.updatedAt = datetime.now().isoformat()

        payload = fil.to_dict()
        filaments[filament_index] = payload
        return payload

    try:
        updated_filament = mutate_filaments(_update_mutation)
        live_filaments = read_filaments()
        updated_filament = _find_filament_by_id(
            live_filaments,
            str(updated_filament.get('id', '') or ''),
            include_deleted=True,
        ) or updated_filament
    except _FilamentNotFound:
        return _route_error_response('Filament not found', 404)
    except PermissionError:
        return _json_error_response(
            'remainingWeight changes require admin approval',
            403,
            'approval_required',
            field='remainingWeight',
        )
    except StorageError as exc:
        return _storage_failure_response('Failed to update filament', exc)

    return jsonify(updated_filament)


@app.route('/api/filaments/<filament_id>', methods=['DELETE'])
@require_admin_session
def delete_filament(filament_id):
    """Soft-delete a filament so history is retained."""

    def _delete_mutation(filaments):
        filament_index = next((i for i, f in enumerate(filaments) if f['id'] == filament_id), None)
        if filament_index is None:
            raise _FilamentNotFound(filament_id)

        fil = Filament.from_dict(filaments[filament_index])
        fil.soft_delete()
        filaments[filament_index] = fil.to_dict()

    try:
        mutate_filaments(_delete_mutation)
    except _FilamentNotFound:
        return _route_error_response('Filament not found', 404)
    except StorageError as exc:
        return _storage_failure_response('Failed to delete filament', exc)

    return jsonify({'message': 'Filament deleted successfully', 'softDeleted': True})


# AMS Integration API Endpoints

@app.route('/api/filaments/<filament_id>/use', methods=['POST'])
@require_api_key
def use_filament(filament_id):
    """Reduce filament usage after print completion"""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return _route_error_response('Request body must be a JSON object', 400)

    try:
        used_weight = float(data.get('usedWeight', 0))
    except (TypeError, ValueError):
        return _route_error_response('usedWeight must be a number', 400)

    print_job = data.get('printJob', 'Unknown')
    print_time = data.get('printTime', 0)

    if used_weight <= 0:
        return _route_error_response('Invalid used weight', 400)

    def _usage_mutation(filaments):
        filament_index = next((i for i, f in enumerate(filaments) if f['id'] == filament_id), None)
        if filament_index is None:
            raise _FilamentNotFound(filament_id)

        if filaments[filament_index].get('deleted', False):
            raise _FilamentNotFound(filament_id)

        fil = Filament.from_dict(filaments[filament_index])
        fil.record_usage(used_weight, print_job, print_time)
        payload = fil.to_dict()
        filaments[filament_index] = payload

        message = f"Used {used_weight}g of {fil.color} {fil.material}. {fil.remainingWeight}g remaining."
        if fil.remainingWeight <= 0:
            message += ' Bundle empty - automatically archived.'

        return {
            'filament': payload,
            'message': message,
            'auto_archived': fil.remainingWeight <= 0,
        }

    try:
        result = mutate_filaments(_usage_mutation)
    except _FilamentNotFound:
        return _route_error_response('Filament not found', 404)
    except StorageError as exc:
        return _storage_failure_response('Failed to update filament usage', exc)

    return jsonify({
        'success': True,
        'filament': result['filament'],
        'message': result['message'],
        'auto_archived': result['auto_archived'],
    })


@app.route('/api/filaments/search', methods=['GET'])
def search_filaments():
    """Search filaments for AMS auto-detection"""
    filaments, error_response = _read_filaments_or_error_response()
    if error_response:
        return error_response

    material = request.args.get('material', '').lower()
    color = request.args.get('color', '').lower()
    brand = request.args.get('brand', '').lower()
    ams_slot = request.args.get('ams_slot', '')

    # Only available spools (active and with remaining weight)
    filtered = [
        f for f in filaments
        if f['remainingWeight'] > 0 and not f.get('archived', False) and not f.get('deleted', False)
    ]

    if material:
        filtered = [f for f in filtered if material in f['material'].lower()]

    if color:
        filtered = [f for f in filtered if color in f['color'].lower()]

    if brand:
        filtered = [f for f in filtered if _brand_matches_bundle(f, brand)]

    # Sort by remaining weight (most full first)
    filtered.sort(key=lambda x: x['remainingWeight'], reverse=True)

    return jsonify({
        'matches': filtered,
        'count': len(filtered),
        'query': {
            'material': material,
            'color': color,
            'brand': brand,
            'ams_slot': ams_slot
        }
    })


@app.route('/api/filaments/bulk-use', methods=['POST'])
@require_api_key
def bulk_use_filaments():
    """Bulk usage for multi-material prints"""
    usage_data = request.get_json(silent=True)
    if not isinstance(usage_data, list):
        return _route_error_response('Expected array of usage data', 400)

    def _bulk_use_mutation(filaments):
        results = []

        for usage in usage_data:
            filament_id = usage.get('id')
            filament_index = next((i for i, f in enumerate(filaments) if f['id'] == filament_id), None)

            if filament_index is None:
                results.append(_route_error_payload('Filament not found', id=filament_id))
                continue

            if filaments[filament_index].get('deleted', False):
                results.append(_route_error_payload('Filament not found', id=filament_id))
                continue

            try:
                used_weight = float(usage.get('usedWeight', 0))
            except (TypeError, ValueError):
                results.append(_route_error_payload('usedWeight must be a number', id=filament_id))
                continue

            if used_weight <= 0:
                results.append(_route_error_payload('Invalid used weight', id=filament_id))
                continue

            fil = Filament.from_dict(filaments[filament_index])
            fil.record_usage(
                used_weight,
                usage.get('printJob', 'Multi-material print'),
                usage.get('printTime', 0),
            )
            filaments[filament_index] = fil.to_dict()

            results.append({
                'id': filament_id,
                'success': True,
                'usedWeight': used_weight,
                'remainingWeight': fil.remainingWeight,
                'filament': f"{fil.color} {fil.material}"
            })

        return results

    try:
        results = mutate_filaments(_bulk_use_mutation)
    except StorageError as exc:
        return _storage_failure_response('Failed to save filament updates', exc)

    return jsonify({
        'results': results,
        'timestamp': datetime.now().isoformat()
    })


@app.route('/api/ams/status', methods=['GET'])
def ams_status():
    """AMS status endpoint for mapping physical slots to inventory"""
    ams_slots = {
        'slot_1': {'filament_id': None, 'material': None, 'color': None},
        'slot_2': {'filament_id': None, 'material': None, 'color': None},
        'slot_3': {'filament_id': None, 'material': None, 'color': None},
        'slot_4': {'filament_id': None, 'material': None, 'color': None}
    }
    
    return jsonify({
        'ams_slots': ams_slots,
        'message': 'AMS integration ready - map filaments to slots in your slicer'
    })


# Backup / Restore Admin Endpoints

@app.route('/api/admin/maintenance', methods=['GET'])
@require_admin_api_key
def get_admin_maintenance_state():
    """Return current maintenance mode state."""
    _audit_admin_event(action='maintenance.get', status='success')
    return jsonify({'maintenance': get_maintenance_state()})


@app.route('/api/admin/maintenance', methods=['POST'])
@require_admin_api_key
def update_admin_maintenance_state():
    """Enable or disable maintenance mode."""
    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return _route_error_response('Request body must be a JSON object', 400)

    if 'enabled' not in payload:
        return _route_error_response('enabled is required', 400)

    enabled = payload.get('enabled')
    if not isinstance(enabled, bool):
        return _route_error_response('enabled must be a boolean', 400)

    try:
        state = set_maintenance_state(enabled, str(payload.get('reason', '') or ''))
    except ValueError as exc:
        return _route_error_response(str(exc), 400)

    LOGGER.warning(
        'maintenance_mode_changed enabled=%s reason=%s remote=%s',
        state['enabled'],
        state['reason'],
        _client_ip(),
    )
    _audit_admin_event(
        action='maintenance.update',
        status='success',
        details={'enabled': state['enabled'], 'reason': state['reason']},
    )
    return jsonify({'success': True, 'maintenance': state})


@app.route('/api/admin/audit/events', methods=['GET'])
@require_admin_api_key
def get_admin_audit_events():
    """Get recent admin audit events."""
    raw_limit = request.args.get('limit', '50')
    try:
        limit = int(raw_limit)
    except (TypeError, ValueError):
        return _route_error_response('limit must be an integer', 400)

    if limit <= 0 or limit > 500:
        return _route_error_response('limit must be between 1 and 500', 400)

    events = tail_admin_events(limit=limit)
    _audit_admin_event(action='audit.events.get', status='success', details={'limit': limit})
    return jsonify({'events': events, 'count': len(events)})


@app.route('/api/admin/audit/verify', methods=['GET'])
@require_admin_api_key
def verify_admin_audit():
    """Verify the admin audit hash chain integrity."""
    verification = verify_admin_audit_chain()
    _audit_admin_event(
        action='audit.verify',
        status='success' if verification.get('valid') else 'failed',
        details={'count': verification.get('count', 0), 'valid': verification.get('valid', False)},
    )
    return jsonify({'verification': verification})

@app.route('/api/admin/backups', methods=['GET'])
@require_admin_api_key
def get_backups():
    """List available inventory backups."""
    backups = list_backups()
    _audit_admin_event(action='backup.list', status='success', details={'count': len(backups)})
    return jsonify({'backups': backups, 'count': len(backups)})


@app.route('/api/admin/backup', methods=['POST'])
@require_admin_api_key
def create_data_backup():
    """Create a backup snapshot of current inventory data."""
    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return _route_error_response('Request body must be a JSON object', 400)

    label = str(payload.get('label', '') or '')
    if len(label) > 100:
        return _route_error_response('label exceeds maximum length of 100 characters', 400)

    try:
        backup = create_backup(label)
    except BackupError as exc:
        LOGGER.error('backup_create_failed error=%s', exc)
        return _route_error_response(str(exc), 400)

    LOGGER.info(
        'backup_created filename=%s size=%s',
        backup.get('filename', ''),
        backup.get('sizeBytes', 0),
    )
    _audit_admin_event(
        action='backup.create',
        status='success',
        details={'filename': backup.get('filename', '')},
    )
    return jsonify({'success': True, 'backup': backup}), 201


@app.route('/api/admin/restore', methods=['POST'])
@require_admin_api_key
def restore_data_backup():
    """Restore inventory data from a named backup file."""
    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return _route_error_response('Request body must be a JSON object', 400)

    filename = str(payload.get('filename', '') or '')
    if not filename:
        return _route_error_response('filename is required', 400)

    try:
        restore_info = restore_backup(filename)
    except FileNotFoundError:
        return _route_error_response('Backup not found', 404)
    except BackupError as exc:
        LOGGER.error('backup_restore_failed filename=%s error=%s', filename, exc)
        return _route_error_response(str(exc), 400)

    # Refresh in-memory auth/bootstrap state in case restore changed data files.
    global API_KEY, ADMIN_API_KEY, SESSION_SECRET
    API_KEY = _load_or_create_api_key()
    ADMIN_API_KEY = _load_or_create_admin_api_key()
    SESSION_SECRET = _load_or_create_session_secret()
    app.config['SECRET_KEY'] = SESSION_SECRET
    with IDEMPOTENCY_LOCK:
        _load_idempotency_store_unlocked()

    LOGGER.warning('backup_restored filename=%s', filename)
    _audit_admin_event(
        action='backup.restore',
        status='success',
        details={'filename': filename},
    )
    return jsonify({'success': True, 'restore': restore_info})


@app.route('/api/admin/api-key/rotate', methods=['POST'])
@require_admin_api_key
def rotate_standard_api_key():
    """Rotate API key and revoke the previous key immediately."""
    global API_KEY

    payload = request.get_json(silent=True)
    if payload is not None and not isinstance(payload, dict):
        return _route_error_response('Request body must be a JSON object', 400)

    reason = ''
    if isinstance(payload, dict):
        reason = str(payload.get('reason', '') or '')
        if len(reason) > MAX_STRING_LENGTH:
            return _route_error_response(
                f'reason exceeds maximum length of {MAX_STRING_LENGTH} characters',
                400,
            )

    old_prefix = API_KEY[:6]
    new_key = _rotate_api_key()

    API_KEY = new_key

    LOGGER.warning(
        'api_key_rotated old_prefix=%s reason=%s',
        old_prefix,
        reason,
    )
    _audit_admin_event(
        action='api_key.rotate',
        status='success',
        details={'reason': reason, 'oldKeyPrefix': old_prefix},
    )
    return jsonify(
        {
            'success': True,
            'apiKey': new_key,
            'keyFile': str(API_KEY_FILE),
            'message': 'API key rotated. Update all remote clients now.',
        }
    )


@app.route('/api/admin/admin-api-key/rotate', methods=['POST'])
@require_admin_api_key
def rotate_privileged_admin_api_key():
    """Rotate admin API key and revoke the previous admin key immediately."""
    global ADMIN_API_KEY

    payload = request.get_json(silent=True)
    if payload is not None and not isinstance(payload, dict):
        return _route_error_response('Request body must be a JSON object', 400)

    reason = ''
    if isinstance(payload, dict):
        reason = str(payload.get('reason', '') or '')
        if len(reason) > MAX_STRING_LENGTH:
            return _route_error_response(
                f'reason exceeds maximum length of {MAX_STRING_LENGTH} characters',
                400,
            )

    old_prefix = ADMIN_API_KEY[:6]
    new_key = _rotate_admin_api_key()

    ADMIN_API_KEY = new_key

    LOGGER.warning(
        'admin_api_key_rotated old_prefix=%s reason=%s',
        old_prefix,
        reason,
    )
    _audit_admin_event(
        action='admin_api_key.rotate',
        status='success',
        details={'reason': reason, 'oldKeyPrefix': old_prefix},
    )
    return jsonify(
        {
            'success': True,
            'adminApiKey': new_key,
            'keyFile': str(ADMIN_API_KEY_FILE),
            'message': 'Admin API key rotated. Update all admin clients now.',
        }
    )


# Archive/History Endpoints

@app.route('/api/filaments/<filament_id>/archive', methods=['POST'])
@require_admin_session
def archive_filament(filament_id):
    """Archive a filament spool (marks as used up, keeps history)"""

    def _archive_mutation(filaments):
        filament_index = next((i for i, f in enumerate(filaments) if f['id'] == filament_id), None)
        if filament_index is None:
            raise _FilamentNotFound(filament_id)

        if filaments[filament_index].get('deleted', False):
            raise _FilamentNotFound(filament_id)

        fil = Filament.from_dict(filaments[filament_index])
        fil.archive()
        payload = fil.to_dict()
        filaments[filament_index] = payload
        return payload

    try:
        payload = mutate_filaments(_archive_mutation)
    except _FilamentNotFound:
        return _route_error_response('Filament not found', 404)
    except StorageError as exc:
        return _storage_failure_response('Failed to archive filament', exc)

    return jsonify({
        'success': True,
        'filament': payload,
        'message': f"Archived {payload['brand']} {payload['color']} {payload['material']}"
    })


@app.route('/api/filaments/<filament_id>/unarchive', methods=['POST'])
@require_session_auth
def unarchive_filament(filament_id):
    """Restore an archived filament"""

    def _unarchive_mutation(filaments):
        filament_index = next((i for i, f in enumerate(filaments) if f['id'] == filament_id), None)
        if filament_index is None:
            raise _FilamentNotFound(filament_id)

        if filaments[filament_index].get('deleted', False):
            raise _FilamentNotFound(filament_id)

        fil = Filament.from_dict(filaments[filament_index])
        fil.unarchive()
        payload = fil.to_dict()
        filaments[filament_index] = payload
        return payload

    try:
        payload = mutate_filaments(_unarchive_mutation)
    except _FilamentNotFound:
        return _route_error_response('Filament not found', 404)
    except StorageError as exc:
        return _storage_failure_response('Failed to unarchive filament', exc)

    return jsonify({
        'success': True,
        'filament': payload,
        'message': f"Restored {payload['brand']} {payload['color']} {payload['material']}"
    })


@app.route('/api/filaments/<filament_id>/split-colors', methods=['POST'])
@require_admin_session
def split_filament_colors(filament_id):
    """Split one multi-color filament row into separate single-color rows."""
    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return _route_error_response('Request body must be a JSON object', 400)

    source_record = _find_filament_by_id(read_filaments(), filament_id, include_deleted=True)
    if not source_record or source_record.get('deleted', False):
        return _route_error_response('Filament not found', 404)

    try:
        split_items = _validate_split_items(source_record, payload)
    except ValueError as exc:
        return _route_error_response(str(exc), 400)

    try:
        backup = create_backup(f'split_{filament_id}')
    except BackupError as exc:
        LOGGER.error('split_backup_create_failed filament_id=%s error=%s', filament_id, exc)
        return _route_error_response(str(exc), 400)

    def _split_mutation(filaments):
        filament_index = next((i for i, f in enumerate(filaments) if f.get('id') == filament_id), None)
        if filament_index is None:
            raise _FilamentNotFound(filament_id)

        if filaments[filament_index].get('deleted', False):
            raise _FilamentNotFound(filament_id)

        original = Filament.from_dict(filaments[filament_index])
        original.archive()
        original_payload = original.to_dict()
        filaments[filament_index] = original_payload

        created_payloads: list[dict] = []
        insert_at = filament_index + 1
        for item in split_items:
            created = Filament.create_new(
                brand=str(item.get('brand', '') or ''),
                material=str(item.get('material', '') or ''),
                color=str(item.get('color', '') or ''),
                weight=float(item.get('weight', 0) or 0),
                remaining_weight=float(item.get('remainingWeight', 0) or 0),
                diameter=float(item.get('diameter', original.diameter) or original.diameter),
                purchase_date=str(item.get('purchaseDate', original.purchaseDate) or original.purchaseDate),
                cost=float(item.get('cost', original.cost) or original.cost),
                notes=str(item.get('notes', original.notes) or original.notes),
            )
            if bool(source_record.get('archived', False)) or created.remainingWeight <= 0:
                created.archive()

            created_payload = created.to_dict()
            filaments.insert(insert_at, created_payload)
            insert_at += 1
            created_payloads.append(created_payload)

        return original_payload, created_payloads

    try:
        original_payload, created_payloads = mutate_filaments(_split_mutation)
    except _FilamentNotFound:
        return _route_error_response('Filament not found', 404)
    except StorageError as exc:
        return _storage_failure_response('Failed to split filament colors', exc)

    backup_filename = str(backup.get('filename', '') or '')
    backup_path = str(DATA_DIR.parent / 'backups' / backup_filename) if backup_filename else ''
    _audit_admin_event(
        action='filament.split',
        status='success',
        details={
            'filamentId': filament_id,
            'createdCount': len(created_payloads),
            'backupFilename': backup_filename,
        },
    )
    LOGGER.info(
        'filament_split_success filament_id=%s created_count=%s backup=%s',
        filament_id,
        len(created_payloads),
        backup_filename,
    )

    return jsonify(
        {
            'success': True,
            'original': original_payload,
            'created': created_payloads,
            'createdCount': len(created_payloads),
            'backup': {
                **backup,
                'path': backup_path,
            },
        }
    )


@app.route('/api/filaments/archived', methods=['GET'])
def get_archived_filaments():
    """Get all archived filaments"""
    filaments, error_response = _read_filaments_or_error_response()
    if error_response:
        return error_response
    archived = [f for f in filaments if f.get('archived', False) and not f.get('deleted', False)]

    return jsonify({
        'filaments': archived,
        'count': len(archived)
    })


@app.route('/api/filaments/active', methods=['GET'])
def get_active_filaments():
    """Get all active (non-archived) filaments"""
    filaments, error_response = _read_filaments_or_error_response()
    if error_response:
        return error_response
    active = [f for f in filaments if not f.get('archived', False) and not f.get('deleted', False)]

    return jsonify({
        'filaments': active,
        'count': len(active)
    })


@app.route('/api/filaments/auto-archive', methods=['POST'])
@require_admin_session
def auto_archive_empty():
    """Automatically archive all empty spools (0g remaining)"""

    def _auto_archive_mutation(filaments):
        archived_count = 0
        archived_list = []

        for i, raw in enumerate(filaments):
            if raw['remainingWeight'] <= 0 and not raw.get('archived', False) and not raw.get('deleted', False):
                fil = Filament.from_dict(raw)
                fil.archive()
                filaments[i] = fil.to_dict()
                archived_count += 1
                archived_list.append(f"{fil.brand} {fil.color}")

        return archived_count, archived_list

    try:
        archived_count, archived_list = mutate_filaments(_auto_archive_mutation)
    except StorageError as exc:
        return _storage_failure_response('Failed to archive empty spools', exc)

    if archived_count > 0:
        return jsonify({
            'success': True,
            'archived_count': archived_count,
            'archived_spools': archived_list,
            'message': f"Archived {archived_count} empty spool(s)"
        })

    return jsonify({
        'success': True,
        'archived_count': 0,
        'message': 'No empty spools to archive'
    })


# Error handlers
@app.errorhandler(404)
def not_found(error):
    return _json_error_response('Not found', 404, 'not_found')


@app.errorhandler(400)
def bad_request(error):
    description = getattr(error, 'description', '') or 'Bad request'
    if description.startswith('The browser (or proxy) sent a request'):
        description = 'Bad request'
    return _json_error_response(description, 400, 'bad_request')


@app.errorhandler(415)
def unsupported_media_type(error):
    description = getattr(error, 'description', '') or 'Unsupported media type'
    return _json_error_response(description, 415, 'unsupported_media_type')


@app.errorhandler(406)
def not_acceptable(error):
    description = getattr(error, 'description', '') or 'Not acceptable'
    return _json_error_response(description, 406, 'not_acceptable')


@app.errorhandler(500)
def internal_error(error):
    LOGGER.error('internal_server_error path=%s error=%s', request.path, error)
    return _json_error_response('Internal server error', 500, 'internal_server_error')


@app.errorhandler(413)
def request_too_large(error):
    return _json_error_response('Request body too large', 413, 'request_body_too_large')


def _configure_access_logging() -> None:
    # Mirror Flask/Werkzeug access logs into the same handlers.
    werkzeug_logger = logging.getLogger('werkzeug')
    if not werkzeug_logger.handlers:
        for handler in LOGGER.handlers:
            werkzeug_logger.addHandler(handler)
    werkzeug_logger.setLevel(LOGGER.level)


def _log_runtime_startup() -> None:
    LOGGER.info('api_starting host=%s port=%s debug=%s', HOST, PORT, DEBUG)
    LOGGER.info('access_local url=http://%s:%s', HOST, PORT)
    if HOST not in ('127.0.0.1', 'localhost', '::1'):
        LOGGER.info('access_network url=http://YOUR_IP_ADDRESS:%s', PORT)
    LOGGER.info('api_key_file path=%s', API_KEY_FILE)
    LOGGER.info('admin_api_key_file path=%s', ADMIN_API_KEY_FILE)
    LOGGER.info(
        'maintenance_mode enabled=%s reason=%s',
        MAINTENANCE_MODE,
        MAINTENANCE_REASON,
    )
    LOGGER.info(
        'admin_network trust_proxy=%s admin_allowed_ips=%s',
        TRUST_PROXY,
        ','.join(ADMIN_ALLOWED_IPS) if ADMIN_ALLOWED_IPS else '<none>',
    )
    LOGGER.info(
        'admin_auth_lockout enabled=%s window=%s max_failures=%s lockout_seconds=%s',
        ADMIN_AUTH_LOCKOUT_ENABLED,
        ADMIN_AUTH_WINDOW_SECONDS,
        ADMIN_AUTH_MAX_FAILURES,
        ADMIN_AUTH_LOCKOUT_SECONDS,
    )
    LOGGER.info(
        (
            'idempotency enabled=%s required_for_write=%s ttl_seconds=%s '
            'max_key_length=%s persistent=%s max_entries=%s store_file=%s'
        ),
        IDEMPOTENCY_ENABLED,
        IDEMPOTENCY_REQUIRED_FOR_WRITE,
        IDEMPOTENCY_KEY_TTL_SECONDS,
        IDEMPOTENCY_MAX_KEY_LENGTH,
        IDEMPOTENCY_PERSISTENT,
        IDEMPOTENCY_MAX_ENTRIES,
        IDEMPOTENCY_STORE_FILE,
    )
    LOGGER.info('admin_audit enabled=%s', ADMIN_AUDIT_ENABLED)
    LOGGER.info(
        'rate_limit enabled=%s window=%s read_max=%s write_max=%s max_body_bytes=%s',
        RATE_LIMIT_ENABLED,
        RATE_LIMIT_WINDOW_SECONDS,
        RATE_LIMIT_MAX_READ_REQUESTS,
        RATE_LIMIT_MAX_WRITE_REQUESTS,
        MAX_REQUEST_BODY_BYTES,
    )
    LOGGER.info('security_headers enabled=%s', SECURITY_HEADERS_ENABLED)
    if PRINT_API_KEY:
        LOGGER.warning('api_key_exposed value=%s', API_KEY)
    else:
        LOGGER.info('api_key_hidden set PRINT_API_KEY=true to print key')
    if PRINT_ADMIN_API_KEY:
        LOGGER.warning('admin_api_key_exposed value=%s', ADMIN_API_KEY)
    else:
        LOGGER.info('admin_api_key_hidden set PRINT_ADMIN_API_KEY=true to print key')
    LOGGER.info('api_ready share network URL if HOST is non-local')


def _load_waitress_serve():
    try:
        from waitress import serve as waitress_serve
    except ImportError as exc:
        raise RuntimeError(
            'Waitress is required for non-development serving. '
            'Install requirements.txt and run with APP_ENV=production, '
            'or use APP_ENV=development for local dev only.'
        ) from exc

    return waitress_serve


def run_api_server() -> None:
    _configure_access_logging()
    _log_runtime_startup()

    if IS_DEV_MODE:
        LOGGER.info('serving_backend=werkzeug mode=development')
        app.run(host=HOST, port=PORT, debug=DEBUG)
        return

    waitress_serve = _load_waitress_serve()
    LOGGER.info('serving_backend=waitress mode=%s threads=%s', APP_ENV, WAITRESS_THREADS)
    waitress_serve(app, host=HOST, port=PORT, threads=WAITRESS_THREADS)


if __name__ == '__main__':
    run_api_server()
