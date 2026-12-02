"""Pure conversion of the site's ``window.ENS_DATA_PARTS`` into domain objects.

Since the December 2026 rebuild, ENS Navegable no longer renders a
``#tablaResumen`` nor ships ``requisitos.js`` and ``norms/ens.js``: the content
iframe (``/ens-navegable-app/index.html``) loads every measure as structured
data into one global. Each measure carries, side by side, what the old site
spread over three sources:

- ``title``, ``dimensionMode`` and ``applicability`` — the summary table row.
- ``rd.introBlocks`` and ``rd.requirementSections`` — the RD 311/2022 wording
  of the measure (the ``base`` section) and of each refuerzo.
- ``ccn808.checks`` — the CCN-STIC 808 questionnaire, one check per measure or
  refuerzo (``mp.s.4``, ``mp.s.4.r1``) with its sub-questions.

The data is external, so its shape is checked here, at the boundary: a wrong
shape raises ``ValueError`` naming where, and the snapshot keeps being served.
"""

from __future__ import annotations

import dataclasses
import re
from collections.abc import Mapping, Sequence
from typing import cast

from ensmcp.domain.models import (
    AuditRequirement,
    Category,
    DimensionLevel,
    SecurityMeasure,
    SystemCategory,
)
from ensmcp.scraping.parsers import parse_category, parse_measure

MEASURE_PARTS = ("measures_org", "measures_op", "measures_mp")
REQUIRED_PARTS = ("groups", *MEASURE_PARTS)

_LEVEL_KEYS = ("bajo", "medio", "alto")
_LEVEL_ORDER = (DimensionLevel.BAJO, DimensionLevel.MEDIO, DimensionLevel.ALTO)
_BASE_SECTION = "base"
_REINFORCEMENT_SECTION = "refuerzo"
_REINFORCEMENT_CHECK = re.compile(r"\.r(\d+)$")
# The en dash the RD prints before every numbered requirement.
_ITEM_DASH = "\u2013"


def parse_ens_data(payload: object) -> tuple[list[Category], list[SecurityMeasure]]:
    """Build the categories and measures out of the whole ``ENS_DATA_PARTS``."""
    parts = _mapping(payload, "ENS_DATA_PARTS")
    categories = [_parse_group(group) for group in _sequence(parts.get("groups"), "groups")]
    measures = [
        _parse_measure_entry(entry)
        for part in MEASURE_PARTS
        for entry in _sequence(parts.get(part), part)
    ]
    _reject_duplicates([category.code for category in categories], "category")
    _reject_duplicates([measure.code for measure in measures], "measure")
    return categories, measures


def _parse_group(entry: object) -> Category:
    group = _mapping(entry, "groups[]")
    return parse_category(_string(group, "id", "group"), _string(group, "title", "group"))


def _parse_measure_entry(entry: object) -> SecurityMeasure:
    raw = _mapping(entry, "measure")
    code = _string(raw, "code", "measure")
    applicability = _mapping(raw.get("applicability"), f"{code}.applicability")
    rd = _mapping(raw.get("rd"), f"{code}.rd")
    sections = [
        _mapping(item, f"{code}.rd.requirementSections[]")
        for item in _sequence(rd.get("requirementSections"), f"{code}.rd.requirementSections")
    ]
    measure = parse_measure(
        code=code,
        title=_string(raw, "title", code),
        dimension_column=_string(raw, "dimensionMode", code),
        level_cells=[_string(applicability, key, f"{code}.applicability") for key in _LEVEL_KEYS],
        norm_text=_norm_text(code, rd, sections),
        reinforcement_texts=_reinforcement_texts(code, sections),
    )
    _require_reinforcement_wording(measure)
    ccn808 = _mapping(raw.get("ccn808"), f"{code}.ccn808")
    requirements = _audit_requirements(measure, _sequence(ccn808.get("checks"), f"{code}.checks"))
    return dataclasses.replace(
        measure,
        description=" ".join(requirement.question for requirement in requirements),
        audit_requirements=requirements,
    )


def _norm_text(
    code: str, rd: Mapping[str, object], sections: Sequence[Mapping[str, object]]
) -> str:
    intro = [
        _string(_mapping(block, f"{code}.rd.introBlocks[]"), "text", f"{code}.rd.introBlocks[]")
        for block in _sequence(rd.get("introBlocks", []), f"{code}.rd.introBlocks")
    ]
    base = [
        line
        for section in sections
        if section.get("type") == _BASE_SECTION
        for line in _section_lines(code, section)
    ]
    if not base:
        raise ValueError(f"{code} has no RD wording: its base requirement section is empty")
    return "\n".join(intro + base)


def _reinforcement_texts(code: str, sections: Sequence[Mapping[str, object]]) -> dict[str, str]:
    texts: dict[str, str] = {}
    for section in sections:
        if section.get("type") != _REINFORCEMENT_SECTION:
            continue
        reinforcement = _string(section, "id", f"{code} refuerzo")
        title = _string(section, "title", f"{code}.{reinforcement}")
        texts[reinforcement] = "\n".join(
            [f"{reinforcement}-{title}.", *_section_lines(code, section)]
        )
    return texts


def _section_lines(code: str, section: Mapping[str, object]) -> list[str]:
    """Render one requirement section the way the RD prints it.

    An item with no text is not a requirement: the site's own extraction split
    a cross-reference off the line before it ("... lo establecido en" followed
    by an item ``op.pl.5``), so it is put back where the RD has it.
    """
    where = f"{code}.rd.requirementSections[]"
    lines = [
        _text(paragraph, where) for paragraph in _sequence(section.get("paragraphs", []), where)
    ]
    for item in _sequence(section.get("items", []), where):
        entry = _mapping(item, where)
        identifier = _string(entry, "id", where)
        text = _text(entry.get("text"), where)
        if not text:
            if not lines:
                raise ValueError(f"{where} item {identifier} has no text and nothing before it")
            lines[-1] = f"{lines[-1].rstrip()} [{identifier}]."
            continue
        lines.append(f"{_ITEM_DASH} [{identifier}] {text}")
        lines.extend(
            f"{_string(sub, 'marker', where)}) {_string(sub, 'text', where)}"
            for sub in (_mapping(raw, where) for raw in _sequence(entry.get("subitems", []), where))
        )
    return lines


def _require_reinforcement_wording(measure: SecurityMeasure) -> None:
    mute = sorted({item.code for item in measure.reinforcements if not item.text})
    if mute:
        raise ValueError(
            f"{measure.code} demands refuerzos {', '.join(mute)} that carry no RD wording"
        )


def _audit_requirements(
    measure: SecurityMeasure, checks: Sequence[object]
) -> tuple[AuditRequirement, ...]:
    """Flatten the 808 checks into the questions an auditor asks, in order.

    Each check contributes its own question and then its sub-questions; two
    real checks (``op.cont.3``, ``mp.sw.1.r3``) carry only the latter. The
    guide no longer files them under "Categoría Básica/Media/Alta", so the
    level is the one at which the RD table first demands what the check is
    about: the measure itself for ``mp.s.4``, its refuerzo for ``mp.s.4.r1``.
    """
    if not checks:
        raise ValueError(f"{measure.code} has no CCN-STIC 808 checks")
    requirements: list[AuditRequirement] = []
    for raw in checks:
        check = _mapping(raw, f"{measure.code}.checks[]")
        identifier = _string(check, "id", f"{measure.code}.checks[]")
        level = _check_level(measure, identifier)
        heading = _text(check.get("question"), f"{identifier}.question")
        questions = [(heading, _flag(check, "essential"))] if heading else []
        questions.extend(
            (_string(sub, "text", identifier), _flag(sub, "essential"))
            for sub in (
                _mapping(item, identifier)
                for item in _sequence(check.get("subchecks", []), identifier)
            )
        )
        if not questions:
            raise ValueError(f"check {identifier} asks nothing: no question and no sub-questions")
        start = len(requirements)
        requirements.extend(
            AuditRequirement(
                position=start + offset,
                code=identifier,
                level=level,
                essential=essential,
                question=question,
            )
            for offset, (question, essential) in enumerate(questions)
        )
    return tuple(requirements)


def _check_level(measure: SecurityMeasure, identifier: str) -> SystemCategory:
    """The lowest level at which the RD table demands what ``identifier`` checks.

    A refuerzo no cell demands (``op.ext.3`` R1) is an optional strengthening
    of the measure, and is asked about from wherever the measure itself is.
    """
    if identifier != measure.code and not identifier.startswith(f"{measure.code}."):
        raise ValueError(f"check {identifier!r} does not belong to measure {measure.code}")
    if not measure.levels:
        raise ValueError(f"{measure.code} applies at no level")
    levels = measure.levels
    reinforcement = _REINFORCEMENT_CHECK.search(identifier)
    if reinforcement is not None:
        demanded = {
            item.level for item in measure.reinforcements if item.code == f"R{reinforcement[1]}"
        }
        levels = frozenset(demanded) or levels
    lowest = next(level for level in _LEVEL_ORDER if level in levels)
    return SystemCategory(lowest.value)


def _reject_duplicates(codes: Sequence[str], kind: str) -> None:
    seen: set[str] = set()
    for code in codes:
        if code in seen:
            raise ValueError(f"duplicate {kind} code: {code}")
        seen.add(code)


def _mapping(value: object, where: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        raise ValueError(f"{where} must be an object, got {type(value).__name__}")
    return cast("Mapping[str, object]", value)


def _sequence(value: object, where: str) -> Sequence[object]:
    if not isinstance(value, list):
        raise ValueError(f"{where} must be a list, got {type(value).__name__}")
    return cast("list[object]", value)


def _text(value: object, where: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{where} must hold text, got {type(value).__name__}")
    return value.strip()


def _string(entry: Mapping[str, object], key: str, where: str) -> str:
    value = _text(entry.get(key), f"{where}.{key}")
    if not value:
        raise ValueError(f"{where}.{key} is empty")
    return value


def _flag(entry: Mapping[str, object], key: str) -> bool:
    return entry.get(key) is True
