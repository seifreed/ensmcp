"""Tests for the pure ``ENS_DATA_PARTS`` parser.

Two halves. The first runs the parser over a real capture of the site's data
(``fixtures/ens_data.json``) and asserts what only the real corpus can say. The
second breaks one field at a time of a minimal entry, because the data is
external and every wrong shape has to stop the read with a message that says
where, instead of publishing a measure with a hole in it.
"""

from __future__ import annotations

import copy
import re
from typing import Any

import pytest

from ensmcp.domain.models import CategoryGroup, DimensionLevel, SecurityMeasure, SystemCategory
from ensmcp.scraping.ens_data import parse_ens_data
from tests.support import MEASURE, REINFORCED_MEASURE, check, ens_data, real_ens_data, require

_REAL = parse_ens_data(real_ens_data())
_CATEGORIES, _MEASURES = _REAL
_BY_CODE = {measure.code: measure for measure in _MEASURES}


def _measure(code: str) -> SecurityMeasure:
    return require(_BY_CODE.get(code), f"no está {code}")


def test_the_real_data_yields_the_whole_anexo_ii() -> None:
    check(len(_MEASURES) == 73, f"{len(_MEASURES)} medidas")
    check(len(_CATEGORIES) == 18, f"{len(_CATEGORIES)} categorías")
    check({category.group for category in _CATEGORIES} == set(CategoryGroup))
    check(all(measure.category_code in {c.code for c in _CATEGORIES} for measure in _MEASURES))


def test_every_real_measure_carries_its_wording_and_its_questionnaire() -> None:
    check(all(measure.norm_text for measure in _MEASURES))
    check(all(measure.description for measure in _MEASURES))
    check(all(measure.audit_requirements for measure in _MEASURES))
    reinforcements = [item for measure in _MEASURES for item in measure.reinforcements]
    check(len({(r.code, m.code) for m in _MEASURES for r in m.reinforcements}) == 92)
    check(all(item.text for item in reinforcements))


def test_the_applicability_cells_agree_with_the_rds_own_prose() -> None:
    """Las tres celdas de cada medida, contra la redacción del propio RD.

    Cada medida trae, además de las celdas, el párrafo "Aplicación de la
    medida" del RD ("Nivel ALTO: mp.s.4+ R1."). Son dos representaciones
    independientes del mismo dato, y aquí se exige que digan lo mismo — que es
    lo que hace fiables los conjuntos de refuerzos que encogen al subir de
    nivel (op.acc.5 deja de ofrecer R1 en medio). Se compara sin espacios
    porque el RD los escribe a su manera ("[R1o R2 o R3]" en mp.com.4).
    """
    compared = []
    for entry in _real_entries():
        application = entry["rd"].get("application")
        if not application:
            continue
        code = entry["code"]
        prose = [
            item.split(":", 1)[1]
            for item in application["items"]
            if re.match(r"(Nivel|Categoría) [A-ZÁ]+:", item)
        ][:3]
        cells = [entry["applicability"][key] for key in ("bajo", "medio", "alto")]
        check(len(prose) == 3, f"{code}: {application['items']}")
        check(
            [_from_prose(code, item) for item in prose] == [_squeezed(cell) for cell in cells],
            f"{code}: el RD dice {prose} y las celdas {cells}",
        )
        compared.append(code)
    check(len(compared) == 72, f"se compararon {len(compared)}")
    check(set(_BY_CODE) - set(compared) == {"mp.info.6"}, "otra medida sin prosa")


def test_the_real_rd_wording_keeps_paragraphs_items_and_subitems() -> None:
    org_3 = _measure("org.3").norm_text.splitlines()
    check(org_3[0].startswith("Se dispondrá de una serie de documentos"), org_3[0])
    check("a) Su control de acceso." in org_3, f"{org_3}")
    op_acc_6 = _measure("op.acc.6").norm_text
    check(op_acc_6.startswith("Esta medida se refiere a personal del organismo"), op_acc_6[:80])


def test_a_cross_reference_the_site_split_off_goes_back_on_its_line() -> None:
    r3 = next(item for item in _measure("mp.com.2").reinforcements if item.code == "R3")
    check(
        r3.text == "R3-Productos certificados.\n"
        "\u2013 [mp.com.2.r3.1] Se usarán productos o servicios que cumplan lo "
        "establecido en [op.pl.5].",
        repr(r3.text),
    )


def test_the_real_questionnaire_is_levelled_by_the_rd_table() -> None:
    op_acc_5 = _measure("op.acc.5")
    levels = {item.code: item.level for item in op_acc_5.audit_requirements}
    check(levels["op.acc.5"] is SystemCategory.BASICA)
    check(levels["op.acc.5.r1"] is SystemCategory.BASICA)
    check(levels["op.acc.5.r5"] is SystemCategory.MEDIA)
    # Un refuerzo que ninguna celda pide se pregunta desde donde aplica la medida.
    op_ext_3 = {item.code: item.level for item in _measure("op.ext.3").audit_requirements}
    check(op_ext_3["op.ext.3.r1"] is SystemCategory.ALTA, f"{op_ext_3}")
    positions = [item.position for item in op_acc_5.audit_requirements]
    check(positions == list(range(len(positions))), f"{positions}")
    check(sum(len(measure.audit_requirements) for measure in _MEASURES) == 638)


def test_a_check_with_no_heading_keeps_its_sub_questions() -> None:
    op_cont_3 = _measure("op.cont.3").audit_requirements
    check(all(item.question for item in op_cont_3))
    check(op_cont_3[0].question.startswith("¿Se puede evidenciar"), op_cont_3[0].question)


def test_the_choice_form_survives() -> None:
    chosen = {
        (item.code, item.level, item.alternative) for item in _measure("op.acc.5").reinforcements
    }
    check(("R1", DimensionLevel.BAJO, True) in chosen)
    check(("R5", DimensionLevel.MEDIO, False) in chosen)


def _real_entries() -> list[dict[str, Any]]:
    data = real_ens_data()
    return [
        entry for part in ("measures_org", "measures_op", "measures_mp") for entry in data[part]
    ]


def _squeezed(text: str) -> str:
    return re.sub(r"\s+", "", text)


def _from_prose(code: str, item: str) -> str:
    """The cell a line of "Aplicación de la medida" amounts to."""
    rest = item.strip().rstrip(".")
    if rest.casefold() == "no aplica":
        return "n.a."
    check(rest.startswith(code), f"{code}: {item!r}")
    return _squeezed(rest[len(code) :]) or "aplica"


def _broken(
    path: tuple[str | int, ...], value: object, measure: dict[str, Any] = MEASURE
) -> dict[str, Any]:
    entry = copy.deepcopy(measure)
    target: Any = entry
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    return ens_data(entry)


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        ([], "ENS_DATA_PARTS must be an object, got list"),
        ({"groups": []}, "measures_org must be a list, got NoneType"),
        ({**ens_data(), "groups": [[]]}, "groups[] must be an object"),
        ({**ens_data(), "groups": [{"id": "org", "title": " "}]}, "group.title is empty"),
        (_broken(("code",), 7), "measure.code must hold text, got int"),
        (_broken(("applicability",), None), "org.1.applicability must be an object"),
        (_broken(("rd", "requirementSections"), []), "org.1 has no RD wording"),
        (_broken(("rd", "introBlocks"), [{"text": ""}]), "introBlocks[].text is empty"),
        (
            _broken(("rd", "requirementSections", 0, "items", 0, "text"), ""),
            "has no text and nothing before it",
        ),
        (
            _broken(("rd", "requirementSections", 0, "items", 0, "subitems"), [{"marker": "a"}]),
            "text must hold text",
        ),
        (
            _broken(("rd", "requirementSections", 1), {"type": "base"}, REINFORCED_MEASURE),
            "demands refuerzos R1",
        ),
        (_broken(("ccn808", "checks"), []), "org.1 has no CCN-STIC 808 checks"),
        (_broken(("ccn808", "checks", 0, "id"), "op.1"), "does not belong to measure org.1"),
        (
            _broken(("applicability",), {"bajo": "n.a.", "medio": "n.a.", "alto": "n.a."}),
            "applies at no level",
        ),
        (
            _broken(("ccn808", "checks", 0), {"id": "org.1", "question": "", "subchecks": []}),
            "asks nothing",
        ),
    ],
)
def test_a_malformed_entry_stops_the_read_saying_where(payload: object, message: str) -> None:
    with pytest.raises(ValueError, match=re.escape(message)):
        parse_ens_data(payload)


def test_a_cross_reference_with_a_line_before_it_is_appended() -> None:
    items = [{"id": "org.1.1", "text": "Cumplirá lo establecido en"}, {"id": "op.pl.5", "text": ""}]
    _, measures = parse_ens_data(_broken(("rd", "requirementSections", 0, "items"), items))

    check(measures[0].norm_text == "\u2013 [org.1.1] Cumplirá lo establecido en [op.pl.5].")


def test_rejects_duplicate_codes() -> None:
    group = {"id": "org", "title": "Marco organizativo"}
    with pytest.raises(ValueError, match="duplicate category code: org"):
        parse_ens_data({**ens_data(MEASURE), "groups": [group, group]})
    with pytest.raises(ValueError, match=r"duplicate measure code: org\.1"):
        parse_ens_data(ens_data(MEASURE, MEASURE))
