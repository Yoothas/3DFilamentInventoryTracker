"""Data models for 3D Filament Inventory Management."""
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any, Iterable, List, Optional
from uuid import uuid4

# Constants
LOW_STOCK_THRESHOLD = 0.2
MAX_PRINT_HISTORY = 10
VALID_MATERIALS = ('PLA', 'ABS', 'PETG', 'TPU', 'ASA', 'Other')
VALID_DIAMETERS = (1.75, 2.85, 3.0)


def normalize_text(value: Any) -> str:
    """Return a trimmed string representation for user-facing text fields."""
    return str(value or '').strip()


def ordered_unique_text(values: Iterable[Any]) -> List[str]:
    """Return case-insensitive unique text values while preserving input order."""
    seen: set[str] = set()
    result: List[str] = []

    for value in values:
        text = normalize_text(value)
        if not text:
            continue

        marker = text.casefold()
        if marker in seen:
            continue

        seen.add(marker)
        result.append(text)

    return result


def parse_brand_values(raw_brand: Any = '', raw_brands: Any = None) -> List[str]:
    """Normalize brand inputs from either a string or a list of strings."""
    values: List[Any] = []

    if isinstance(raw_brands, list):
        values.extend(raw_brands)
    elif raw_brands is not None:
        values.extend(str(raw_brands).split(','))

    if raw_brand is not None:
        values.extend(str(raw_brand).split(','))

    return ordered_unique_text(values)


def build_brand_summary(brands: Iterable[Any]) -> str:
    """Build the single display string used for bundle summaries."""
    return ', '.join(ordered_unique_text(brands))


def parse_color_values(raw_color: Any = '', raw_colors: Any = None) -> List[str]:
    """Normalize color inputs from either a string or a list of strings."""
    values: List[Any] = []

    if isinstance(raw_colors, list):
        values.extend(raw_colors)
    elif raw_colors is not None:
        values.extend(str(raw_colors).split(','))

    if raw_color is not None:
        values.extend(str(raw_color).split(','))

    return ordered_unique_text(values)


def build_color_summary(colors: Iterable[Any]) -> str:
    """Build the single display string used for bundle color summaries."""
    return ', '.join(ordered_unique_text(colors))


def filament_bundle_key(material: Any, color: Any = None) -> str:
    """Return a canonical material/color key used for same-row matching."""
    mat = normalize_text(material).casefold()
    colors = build_color_summary(parse_color_values(color)).casefold()
    if mat and colors:
        return f'{mat}::{colors}'
    return mat or colors


@dataclass
class PrintRecord:
    date: str
    usedWeight: float
    printJob: str
    printTime: float
    remainingAfter: float


@dataclass
class Filament:
    id: str
    brand: str
    material: str
    color: str
    weight: float
    remainingWeight: float
    diameter: float = 1.75
    purchaseDate: str = ''
    cost: float = 0.0
    notes: str = ''
    createdAt: str = ''
    updatedAt: str = ''
    lastUsed: str = ''
    archived: bool = False
    archivedAt: str = ''
    deleted: bool = False
    deletedAt: str = ''
    brands: List[str] = field(default_factory=list)
    colors: List[str] = field(default_factory=list)
    printHistory: List[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        """Convert to JSON-serializable dict, omitting empty optional fields."""
        d = asdict(self)
        brands = parse_brand_values(d.get('brand', ''), d.get('brands', []))
        colors = parse_color_values(d.get('color', ''), d.get('colors', []))
        d['brands'] = brands
        d['brand'] = build_brand_summary(brands)
        d['colors'] = colors
        d['color'] = build_color_summary(colors)
        # Remove empty string fields to keep JSON clean
        return {k: v for k, v in d.items() if v != '' and v != [] or k in (
            'id', 'brand', 'material', 'color', 'weight',
            'remainingWeight', 'diameter', 'archived', 'deleted'
        )}

    @classmethod
    def from_dict(cls, data: dict) -> 'Filament':
        """Create a Filament from a raw dict (e.g. loaded from JSON)."""
        brands = parse_brand_values(data.get('brand'), data.get('brands'))
        colors = parse_color_values(data.get('color'), data.get('colors'))
        return cls(
            id=str(data.get('id', '')),
            brand=build_brand_summary(brands),
            brands=brands,
            color=build_color_summary(colors),
            colors=colors,
            material=str(data.get('material') or ''),
            weight=float(data.get('weight', 0)),
            remainingWeight=float(data.get('remainingWeight', data.get('weight', 0))),
            diameter=float(data.get('diameter', 1.75)),
            purchaseDate=str(data.get('purchaseDate') or ''),
            cost=float(data.get('cost', 0)),
            notes=str(data.get('notes') or ''),
            createdAt=str(data.get('createdAt') or ''),
            updatedAt=str(data.get('updatedAt') or ''),
            lastUsed=str(data.get('lastUsed') or ''),
            archived=bool(data.get('archived', False)),
            archivedAt=str(data.get('archivedAt') or ''),
            deleted=bool(data.get('deleted', False)),
            deletedAt=str(data.get('deletedAt') or ''),
            printHistory=list(data.get('printHistory') or []),
        )

    @classmethod
    def create_new(
        cls,
        brand: str,
        material: str,
        color: str,
        weight: float,
        remaining_weight: Optional[float] = None,
        diameter: float = 1.75,
        purchase_date: str = '',
        cost: float = 0.0,
        notes: str = '',
        brands: Optional[List[str]] = None,
        colors: Optional[List[str]] = None,
    ) -> 'Filament':
        """Factory for creating a new filament with auto-generated id and timestamp."""
        normalized_brands = parse_brand_values(brand, brands)
        normalized_colors = parse_color_values(color, colors)
        return cls(
            id=uuid4().hex,
            brand=build_brand_summary(normalized_brands),
            brands=normalized_brands,
            color=build_color_summary(normalized_colors),
            colors=normalized_colors,
            material=material,
            weight=weight,
            remainingWeight=remaining_weight if remaining_weight is not None else weight,
            diameter=diameter,
            purchaseDate=purchase_date,
            cost=cost,
            notes=notes,
            createdAt=datetime.now().isoformat(),
        )

    @property
    def remaining_ratio(self) -> float:
        """Remaining weight as a ratio (0.0 – 1.0)."""
        if self.weight <= 0:
            return 0.0
        return max(min(self.remainingWeight / self.weight, 1.0), 0.0)

    @property
    def is_low_stock(self) -> bool:
        return self.remaining_ratio < LOW_STOCK_THRESHOLD

    @property
    def used_weight(self) -> float:
        return max(self.weight - self.remainingWeight, 0)

    def record_usage(self, used_weight: float, print_job: str = 'Unknown', print_time: float = 0) -> None:
        """Deduct usage and append to print history."""
        self.remainingWeight = max(0, self.remainingWeight - used_weight)
        now = datetime.now().isoformat()

        self.printHistory.append({
            'date': now,
            'usedWeight': used_weight,
            'printJob': print_job,
            'printTime': print_time,
            'remainingAfter': self.remainingWeight,
        })
        # Keep bounded history
        self.printHistory = self.printHistory[-MAX_PRINT_HISTORY:]

        self.lastUsed = now
        self.updatedAt = now

        if self.remainingWeight <= 0:
            self.archive()

    def archive(self) -> None:
        """Mark spool as archived."""
        now = datetime.now().isoformat()
        self.archived = True
        self.archivedAt = now
        self.updatedAt = now

    def soft_delete(self) -> None:
        """Soft-delete a spool so history is retained while hidden from normal views."""
        now = datetime.now().isoformat()
        self.deleted = True
        self.deletedAt = now
        self.archived = True
        self.archivedAt = self.archivedAt or now
        self.updatedAt = now

    def unarchive(self) -> None:
        """Restore an archived spool."""
        self.archived = False
        self.archivedAt = ''
        self.updatedAt = datetime.now().isoformat()
