"""Maintenance mode state helpers extracted from app.py."""

from __future__ import annotations


def build_maintenance_state(
    *,
    enabled: bool,
    reason: str,
    updated_at: str,
) -> dict[str, str | bool]:
    """Return a normalized maintenance state snapshot."""
    return {
        'enabled': bool(enabled),
        'reason': str(reason or ''),
        'updatedAt': updated_at,
    }


def reset_maintenance_state(
    *,
    default_enabled: bool,
    default_reason: str,
    updated_at: str,
) -> dict[str, str | bool]:
    """Return the default maintenance state snapshot."""
    return build_maintenance_state(
        enabled=default_enabled,
        reason=default_reason,
        updated_at=updated_at,
    )


def snapshot_maintenance_state(
    *,
    enabled: bool,
    reason: str,
    updated_at: str,
) -> dict[str, str | bool]:
    """Return a copy of the current maintenance state."""
    return build_maintenance_state(
        enabled=enabled,
        reason=reason,
        updated_at=updated_at,
    )


def set_maintenance_state(
    *,
    current_enabled: bool,
    current_reason: str,
    enabled: bool,
    reason: str,
    default_reason: str,
    max_string_length: int,
    updated_at: str,
) -> dict[str, str | bool]:
    """Return the next maintenance state after applying one update."""
    clean_reason = str(reason or '').strip()
    if len(clean_reason) > max_string_length:
        raise ValueError(f'reason exceeds maximum length of {max_string_length} characters')

    next_enabled = bool(enabled)
    next_reason = str(current_reason or '')
    if clean_reason:
        next_reason = clean_reason
    elif next_enabled and not next_reason:
        next_reason = default_reason
    elif not next_enabled:
        next_reason = clean_reason

    return build_maintenance_state(
        enabled=next_enabled,
        reason=next_reason,
        updated_at=updated_at,
    )