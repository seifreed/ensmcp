"""Pure text-to-domain conversion, independent of how the text was found.

These functions never touch Patchright or the network — they take plain
strings already extracted from the DOM and build domain objects. The shape
of those strings (a "Categoría"/dimension-letters column, three Bajo/Medio/
Alto cells) is the one ENS Navegable uses for each measure's ``dimensionMode``
and ``applicability`` (see ``ens_data``).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from ensmcp.domain.applicability import parse_levels as parse_levels
from ensmcp.domain.applicability import parse_reinforcements as parse_reinforcements
from ensmcp.domain.models import (
    AuditRequirement,
    Category,
    CategoryGroup,
    SecurityDimension,
    SecurityMeasure,
)

_DIMENSION_LABELS: dict[str, SecurityDimension] = {
    "c": SecurityDimension.CONFIDENCIALIDAD,
    "confidencialidad": SecurityDimension.CONFIDENCIALIDAD,
    "i": SecurityDimension.INTEGRIDAD,
    "integridad": SecurityDimension.INTEGRIDAD,
    "d": SecurityDimension.DISPONIBILIDAD,
    "disponibilidad": SecurityDimension.DISPONIBILIDAD,
    "a": SecurityDimension.AUTENTICIDAD,
    "autenticidad": SecurityDimension.AUTENTICIDAD,
    "t": SecurityDimension.TRAZABILIDAD,
    "trazabilidad": SecurityDimension.TRAZABILIDAD,
}

_APPLIES_TO_WHOLE_CATEGORY_LABEL = "categoría"


def parse_dimension(label: str) -> SecurityDimension:
    """Map a single dimension label (letter or full word, any case)."""
    key = label.strip().casefold()
    if key not in _DIMENSION_LABELS:
        raise ValueError(f"Unknown security dimension label: {label!r}")
    return _DIMENSION_LABELS[key]


def parse_dimension_labels(column_text: str) -> frozenset[SecurityDimension]:
    """Parse the "Por categoría o dimensión(es)" column of a measure row.

    "Categoría" means the measure applies across every dimension; anything
    else is a whitespace-separated list of dimension letters (e.g. "C I").
    The real table never leaves this column blank, so an empty/whitespace-only
    cell is a missing value, not "zero dimensions": raising surfaces a
    malformed row instead of silently building a dimensionless measure that no
    dimension filter could ever match.
    """
    normalized = column_text.strip()
    if not normalized:
        raise ValueError("measure dimension column is empty")
    if normalized.casefold() == _APPLIES_TO_WHOLE_CATEGORY_LABEL:
        return frozenset(SecurityDimension)
    return frozenset(parse_dimension(part) for part in normalized.split())


def parse_category_group(category_code: str) -> CategoryGroup:
    """Derive the org/op/mp group a category belongs to from its code."""
    prefix = category_code.split(".")[0]
    try:
        return CategoryGroup(prefix)
    except ValueError as exc:
        raise ValueError(f"Unknown category group prefix: {prefix!r}") from exc


def parse_category(code: str, name: str) -> Category:
    """Build a Category from its raw code and display name."""
    return Category(code=code, name=name, group=parse_category_group(code))


def parse_measure(
    code: str,
    title: str,
    dimension_column: str,
    level_cells: Sequence[str],
    description: str = "",
    norm_text: str = "",
    reinforcement_texts: Mapping[str, str] | None = None,
    audit_requirements: tuple[AuditRequirement, ...] = (),
) -> SecurityMeasure:
    """Build a SecurityMeasure from one measure's code, title and table cells.

    ``category_code`` is derived from ``code`` (e.g. "mp.if.1" -> "mp.if"),
    matching the real table's structure instead of requiring the caller to
    track it separately. Reinforcements and the verbatim level cells are read
    from ``level_cells``; the texts default to empty for callers, such as
    tests, that only care about the table half of a measure.
    """
    return SecurityMeasure(
        code=code,
        title=title,
        description=description,
        norm_text=norm_text,
        category_code=code.rsplit(".", 1)[0],
        dimensions=parse_dimension_labels(dimension_column),
        levels=parse_levels(level_cells),
        reinforcements=parse_reinforcements(level_cells, reinforcement_texts),
        raw_levels=tuple(level_cells),
        audit_requirements=audit_requirements,
    )
