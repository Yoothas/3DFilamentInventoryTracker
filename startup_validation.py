"""Startup and runtime validation helpers extracted from app.py."""

from __future__ import annotations

import ipaddress


class BootstrapConfigurationError(RuntimeError):
    """Raised when required bootstrap credentials are missing or unsafe."""


class StartupValidationError(RuntimeError):
    """Raised when critical startup configuration or state is invalid."""


def host_is_loopback(host: str) -> bool:
    """Return True when configured host is local-only."""
    candidate = (host or '').strip().strip('[]').lower()
    if candidate in ('127.0.0.1', 'localhost', '::1'):
        return True

    try:
        return ipaddress.ip_address(candidate).is_loopback
    except ValueError:
        return False


def validate_session_cookie_configuration(
    *,
    session_cookie_samesite: str,
    valid_session_cookie_samesite,
    is_dev_mode: bool,
    session_cookie_secure: bool,
    host: str,
) -> None:
    """Reject unsafe session-cookie settings outside development/test mode."""
    if session_cookie_samesite not in valid_session_cookie_samesite:
        raise RuntimeError(
            'SESSION_COOKIE_SAMESITE must be one of Lax, Strict, or None'
        )

    if is_dev_mode:
        return

    if session_cookie_samesite == 'None' and not session_cookie_secure:
        raise RuntimeError(
            'SESSION_COOKIE_SECURE must be true when SESSION_COOKIE_SAMESITE is None'
        )

    if not host_is_loopback(host) and not session_cookie_secure:
        raise RuntimeError(
            'SESSION_COOKIE_SECURE must be true outside development when HOST is not loopback'
        )


def validate_admin_allowlist_configuration(admin_allowed_ips: tuple[str, ...]) -> None:
    """Reject invalid admin IP allowlist entries at startup."""
    for entry in admin_allowed_ips:
        candidate = str(entry or '').strip()
        if not candidate:
            continue
        if candidate in {'*', 'localhost'}:
            continue

        try:
            ipaddress.ip_network(candidate, strict=False)
        except ValueError as exc:
            raise StartupValidationError(
                f'ADMIN_ALLOWED_IPS contains invalid entry: {candidate}'
            ) from exc


def validate_secret_value(secret_label: str, secret_file, value: str) -> str:
    """Reject blank or suspiciously short persisted auth/bootstrap secrets."""
    normalized = str(value or '').strip()
    if not normalized:
        raise StartupValidationError(f'{secret_label} file is empty: {secret_file}')

    if len(normalized) < 20:
        raise StartupValidationError(
            f'{secret_label} file appears too short (len={len(normalized)}): {secret_file}'
        )

    return normalized


def validate_bootstrap_users(users: list[dict]) -> None:
    """Reject corrupt active-user records needed for authentication bootstrap."""
    active_admin_present = False
    active_non_admin_present = False

    for user in users:
        if not bool(user.get('active', True)):
            continue

        user_id = str(user.get('id', '') or '').strip()
        username = str(user.get('username', '') or '').strip()
        password_hash = str(user.get('passwordHash', '') or '').strip()
        role = str(user.get('role', '') or '').strip().lower()

        if not user_id:
            raise StartupValidationError('Active user record is missing id')
        if not username:
            raise StartupValidationError('Active user record is missing username')
        if not password_hash:
            raise StartupValidationError(f'Active user {username} is missing passwordHash')
        if role not in {'admin', 'user'}:
            raise StartupValidationError(
                f'Active user {username} has invalid role: {role or "<missing>"}'
            )

        if role == 'admin':
            active_admin_present = True
        else:
            active_non_admin_present = True

    if not active_admin_present:
        raise StartupValidationError('At least one active admin user is required at startup')
    if not active_non_admin_present:
        raise StartupValidationError('At least one active non-admin user is required at startup')


def validate_startup_configuration(
    *,
    session_cookie_samesite: str,
    valid_session_cookie_samesite,
    is_dev_mode: bool,
    session_cookie_secure: bool,
    host: str,
    admin_allowed_ips: tuple[str, ...],
) -> None:
    """Run lightweight fail-fast validation for critical startup config."""
    validate_session_cookie_configuration(
        session_cookie_samesite=session_cookie_samesite,
        valid_session_cookie_samesite=valid_session_cookie_samesite,
        is_dev_mode=is_dev_mode,
        session_cookie_secure=session_cookie_secure,
        host=host,
    )
    validate_admin_allowlist_configuration(admin_allowed_ips)


def validate_missing_bootstrap_credentials(
    *,
    role: str,
    password: str,
    is_dev_mode: bool,
    dev_default_admin_password: str,
    dev_default_user_password: str,
    app_env: str,
) -> None:
    """Require explicit non-default bootstrap passwords outside dev/test."""
    if is_dev_mode:
        return

    if not password:
        raise BootstrapConfigurationError(
            f'Missing {role} bootstrap password. Set DEFAULT_{role.upper()}_PASSWORD '
            'or pre-provision the user store before startup.'
        )

    if password in {dev_default_admin_password, dev_default_user_password}:
        raise BootstrapConfigurationError(
            f'DEFAULT_{role.upper()}_PASSWORD must not use the built-in development default '
            f'when APP_ENV={app_env}'
        )