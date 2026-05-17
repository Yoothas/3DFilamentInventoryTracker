"""Shared data-access layer for filament inventory.

Provides read/write helpers with cross-process file locking and common
utility functions used by both the API and the dashboard.
"""
import json
import logging
from pathlib import Path
from typing import Any, Callable, Dict, List, TypeVar

from filelock import FileLock, Timeout

from models import (
    MAX_PRINT_HISTORY,
    Filament,
    build_brand_summary,
    build_color_summary,
    filament_bundle_key,
    ordered_unique_text,
    parse_brand_values,
    parse_color_values,
)

DATA_DIR = Path(__file__).parent / 'data'
DATA_FILE = DATA_DIR / 'filaments.json'
LOCK_FILE = DATA_DIR / 'filaments.json.lock'
LOGGER = logging.getLogger('filament_api.storage')

_T = TypeVar('_T')


class StorageError(RuntimeError):
    """Raised when filament storage cannot be read or written safely."""


def _coerce_float(value: Any, default: float = 0.0) -> float:
    """Best-effort numeric coercion for persisted filament fields."""
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _first_non_empty(records: List[Dict[str, Any]], field: str, default: Any = '') -> Any:
    """Return the first non-empty field value from a list of records."""
    for record in records:
        value = record.get(field)
        if isinstance(value, str):
            value = value.strip()
        if value not in (None, ''):
            return value
    return default


def _earliest_non_empty(records: List[Dict[str, Any]], field: str) -> str:
    """Return the earliest non-empty ISO-like string value for a field."""
    values = [str(record.get(field) or '').strip() for record in records if str(record.get(field) or '').strip()]
    return min(values) if values else ''


def _latest_non_empty(records: List[Dict[str, Any]], field: str) -> str:
    """Return the latest non-empty ISO-like string value for a field."""
    values = [str(record.get(field) or '').strip() for record in records if str(record.get(field) or '').strip()]
    return max(values) if values else ''


def _merge_notes(records: List[Dict[str, Any]]) -> str:
    """Collapse multiple note fields into one bundle-level summary."""
    notes = ordered_unique_text(record.get('notes', '') for record in records)
    return ' | '.join(notes)


def _merge_print_history(records: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Combine print history across merged bundle records."""
    entries: List[Dict[str, Any]] = []

    for record in records:
        raw_history = record.get('printHistory') or []
        if not isinstance(raw_history, list):
            continue

        for item in raw_history:
            if isinstance(item, dict):
                entries.append(item)

    entries.sort(key=lambda item: str(item.get('date') or ''))
    return entries[-MAX_PRINT_HISTORY:]


def _expand_record_by_color(record: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Split legacy multi-color records into one record per color."""
    colors = parse_color_values(record.get('color'), record.get('colors'))
    if len(colors) <= 1:
        return [record]

    count = len(colors)
    total_weight = _coerce_float(record.get('weight'))
    total_remaining = _coerce_float(record.get('remainingWeight', record.get('weight')))
    total_cost = _coerce_float(record.get('cost'))
    base_id = str(record.get('id') or '')

    expanded: List[Dict[str, Any]] = []
    for index, color in enumerate(colors):
        split = dict(record)
        split['id'] = f"{base_id}::{index + 1}" if base_id else f"split::{index + 1}"
        split['color'] = color
        split['colors'] = [color]
        split['weight'] = total_weight / count if count else total_weight
        split['remainingWeight'] = total_remaining / count if count else total_remaining
        split['cost'] = total_cost / count if count else total_cost
        expanded.append(split)

    return expanded


def _merge_filament_group(records: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Merge same-material records into one bundle."""
    primary = next((record for record in records if record.get('id')), records[0])
    brands: List[str] = []
    colors: List[str] = []
    for record in records:
        brands.extend(parse_brand_values(record.get('brand'), record.get('brands')))
        colors.extend(parse_color_values(record.get('color'), record.get('colors')))

    total_weight = sum(_coerce_float(record.get('weight')) for record in records)
    total_remaining = sum(
        _coerce_float(record.get('remainingWeight', record.get('weight')))
        for record in records
    )
    archived = total_remaining <= 0 or all(bool(record.get('archived', False)) for record in records)
    deleted = bool(primary.get('deleted', False))

    merged = {
        'id': str(primary.get('id') or ''),
        'brand': build_brand_summary(brands),
        'brands': ordered_unique_text(brands),
        'material': _first_non_empty(records, 'material'),
        'color': build_color_summary(colors),
        'colors': ordered_unique_text(colors),
        'weight': total_weight,
        'remainingWeight': total_remaining,
        'diameter': float(_first_non_empty(records, 'diameter', 1.75) or 1.75),
        'purchaseDate': _earliest_non_empty(records, 'purchaseDate'),
        'cost': sum(_coerce_float(record.get('cost')) for record in records),
        'notes': _merge_notes(records),
        'createdAt': _earliest_non_empty(records, 'createdAt'),
        'updatedAt': _latest_non_empty(records, 'updatedAt'),
        'lastUsed': _latest_non_empty(records, 'lastUsed'),
        'archived': archived,
        'archivedAt': _latest_non_empty(records, 'archivedAt') if archived else '',
        'deleted': deleted,
        'deletedAt': _latest_non_empty(records, 'deletedAt') if deleted else '',
        'printHistory': _merge_print_history(records),
    }
    return Filament.from_dict(merged).to_dict()


def _canonicalize_filament_record(record: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize one stored filament row without bundling it with others."""
    return Filament.from_dict(record).to_dict()


def normalize_filament_records(filaments: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Return canonical per-record rows while preserving the stored record boundaries."""
    normalized: List[Dict[str, Any]] = []
    for record in filaments:
        if not isinstance(record, dict):
            continue
        normalized.append(_canonicalize_filament_record(record))
    return normalized


def ensure_data_file() -> None:
    """Create data directory and empty JSON list if they don't exist."""
    DATA_DIR.mkdir(exist_ok=True)
    if not DATA_FILE.exists():
        with open(DATA_FILE, 'w', encoding='utf-8') as f:
            json.dump([], f, indent=2)


def _read_filaments_unlocked() -> List[Dict[str, Any]]:
    """Read filaments while the caller already holds the file lock."""
    if not DATA_FILE.exists():
        raise StorageError(f'storage file missing: {DATA_FILE}')

    try:
        with open(DATA_FILE, 'r', encoding='utf-8') as f:
            data = json.load(f)
    except json.JSONDecodeError as exc:
        raise StorageError('storage JSON is malformed') from exc
    except OSError as exc:
        raise StorageError('storage file read failed') from exc

    if isinstance(data, list):
        return data

    if isinstance(data, dict):
        filaments = data.get('filaments', [])
        if isinstance(filaments, list):
            return filaments

    raise StorageError('storage JSON has unexpected shape')


def _write_filaments_unlocked(filaments: List[Dict[str, Any]]) -> None:
    """Write filaments while the caller already holds the file lock."""
    temp_path = DATA_FILE.with_name(f'{DATA_FILE.name}.tmp')
    try:
        with open(temp_path, 'w', encoding='utf-8') as f:
            json.dump(filaments, f, indent=2)
        temp_path.replace(DATA_FILE)
    except OSError as exc:
        try:
            temp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise StorageError('storage file write failed') from exc


def read_filaments() -> List[Dict[str, Any]]:
    """Read filaments from JSON file with cross-process lock."""
    try:
        with FileLock(LOCK_FILE, timeout=10):
            return normalize_filament_records(_read_filaments_unlocked())
    except Timeout as exc:
        LOGGER.error('read_filaments_lock_timeout file=%s error=%s', DATA_FILE, exc)
        raise StorageError('storage lock timeout during read') from exc
    except StorageError as exc:
        LOGGER.error('read_filaments_failed file=%s error=%s', DATA_FILE, exc)
        raise


def write_filaments(filaments: List[Dict[str, Any]]) -> bool:
    """Write filaments to JSON file with cross-process lock."""
    try:
        with FileLock(LOCK_FILE, timeout=10):
            _write_filaments_unlocked(normalize_filament_records(filaments))
        return True
    except (Timeout, StorageError) as exc:
        LOGGER.error('write_filaments_failed file=%s error=%s', DATA_FILE, exc)
        return False


def mutate_filaments(mutator: Callable[[List[Dict[str, Any]]], _T]) -> _T:
    """Perform atomic read-modify-write under one lock.

    The mutator receives the in-memory list and may modify it in place.
    Any exception raised by mutator is propagated and prevents persistence.
    """
    try:
        with FileLock(LOCK_FILE, timeout=10):
            filaments = normalize_filament_records(_read_filaments_unlocked())
            result = mutator(filaments)
            _write_filaments_unlocked(normalize_filament_records(filaments))
            return result
    except Timeout as exc:
        LOGGER.error('mutate_filaments_lock_timeout file=%s error=%s', DATA_FILE, exc)
        raise StorageError('storage lock timeout during mutation') from exc
    except StorageError as exc:
        LOGGER.error('mutate_filaments_failed file=%s error=%s', DATA_FILE, exc)
        raise


def remaining_ratio(filament: Dict[str, Any]) -> float:
    """Return remaining weight as a ratio between 0.0 and 1.0."""
    weight = filament.get('weight') or 0
    if weight <= 0:
        return 0.0
    remaining = filament.get('remainingWeight') or 0
    return max(min(remaining / weight, 1.0), 0.0)
