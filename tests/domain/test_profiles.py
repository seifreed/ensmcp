"""System profile aggregation and compliance-profile inheritance."""

from __future__ import annotations

import pytest

from ensmcp.domain.models import DimensionLevel, SecurityDimension
from ensmcp.domain.profiles import (
    ComplianceProfile,
    DimensionAssessment,
    DimensionProfile,
    EffectiveDimension,
    ProfileComponent,
    ResolvedComplianceProfile,
    SubsystemProfile,
    SystemProfile,
    effective_dimensions,
    explain_profile_measure,
    resolve_compliance_profile,
    resolve_profile_scope,
)
from ensmcp.snapshot.repository import SnapshotRepository
from tests.support import check, require


def _assessment(level: DimensionLevel, reason: str) -> DimensionAssessment:
    return DimensionAssessment(level, reason)


def test_effective_dimensions_take_maxima_and_keep_every_justification() -> None:
    result = effective_dimensions(
        DimensionProfile(confidencialidad=_assessment(DimensionLevel.BAJO, "base")),
        source="system:portal",
        information_assets=(
            ProfileComponent(
                "contracts",
                "Contratos",
                DimensionProfile(
                    confidencialidad=_assessment(DimensionLevel.ALTO, "datos reservados")
                ),
            ),
        ),
        services=(
            ProfileComponent(
                "tendering",
                "Licitación",
                DimensionProfile(disponibilidad=_assessment(DimensionLevel.MEDIO, "servicio 24x7")),
            ),
        ),
    )

    confidentiality = result[SecurityDimension.CONFIDENCIALIDAD]
    check(confidentiality.level is DimensionLevel.ALTO)
    check([item.justification for item in confidentiality.evidence] == ["base", "datos reservados"])
    check(result[SecurityDimension.DISPONIBILIDAD].level is DimensionLevel.MEDIO)


def test_subsystem_can_inherit_evidence_and_apply_a_profile_override() -> None:
    inherited = {
        SecurityDimension.INTEGRIDAD: EffectiveDimension(
            DimensionLevel.ALTO,
            (),
        )
    }
    result = effective_dimensions(
        DimensionProfile(autenticidad=_assessment(DimensionLevel.BAJO, "cuentas locales")),
        source="subsystem:backoffice",
        inherited=inherited,
        overrides=DimensionProfile(integridad=_assessment(DimensionLevel.MEDIO, "PCE aprobado")),
    )

    check(result[SecurityDimension.INTEGRIDAD].level is DimensionLevel.MEDIO)
    check(result[SecurityDimension.INTEGRIDAD].evidence[-1].source == "compliance_profile")
    check(result[SecurityDimension.AUTENTICIDAD].level is DimensionLevel.BAJO)


def test_subsystem_applies_a_compliance_override_once() -> None:
    profile = SystemProfile(
        "portal",
        "Portal",
        "Sede",
        dimensions=DimensionProfile(integridad=_assessment(DimensionLevel.ALTO, "valoración base")),
        subsystems=(SubsystemProfile("backoffice", "Backoffice"),),
    )
    controls = ResolvedComplianceProfile(
        overrides=DimensionProfile(
            integridad=_assessment(DimensionLevel.MEDIO, "override sectorial")
        )
    )

    result = resolve_profile_scope(profile, controls, "backoffice")
    evidence = result.dimensions[SecurityDimension.INTEGRIDAD].evidence

    check([item.source for item in evidence].count("compliance_profile") == 1)


def test_compliance_profile_inheritance_resolves_child_precedence() -> None:
    profiles = (
        ComplianceProfile(
            "base",
            profile_overrides=DimensionProfile(
                disponibilidad=_assessment(DimensionLevel.MEDIO, "base")
            ),
            additional_measures=("org.1", "op.pl.1"),
            excluded_measures=("mp.if.1",),
        ),
        ComplianceProfile(
            "sector",
            inherits="base",
            profile_overrides=DimensionProfile(
                disponibilidad=_assessment(DimensionLevel.ALTO, "sector")
            ),
            additional_measures=("mp.if.1",),
            excluded_measures=("op.pl.1",),
        ),
    )

    result = resolve_compliance_profile(profiles, "sector")

    check(result.chain == ("base", "sector"))
    check(require(result.overrides.disponibilidad).level is DimensionLevel.ALTO)
    check(result.additional_measures == frozenset({"org.1", "mp.if.1"}))
    check(result.excluded_measures == frozenset({"op.pl.1"}))
    check(resolve_compliance_profile(profiles, None).chain == ())


def test_compliance_profile_rejects_duplicates_unknown_parents_and_cycles() -> None:
    with pytest.raises(ValueError, match="deben ser únicos"):
        resolve_compliance_profile((ComplianceProfile("same"), ComplianceProfile("same")), "same")
    with pytest.raises(ValueError, match="desconocido"):
        resolve_compliance_profile((ComplianceProfile("child", inherits="missing"),), "child")
    with pytest.raises(ValueError, match="circular"):
        resolve_compliance_profile(
            (ComplianceProfile("a", inherits="b"), ComplianceProfile("b", inherits="a")),
            "a",
        )
    with pytest.raises(ValueError, match="añadir y excluir"):
        resolve_compliance_profile(
            (
                ComplianceProfile(
                    "contradictory",
                    additional_measures=("org.1",),
                    excluded_measures=("org.1",),
                ),
            ),
            "contradictory",
        )


def test_explain_profile_measure_clears_requirements_when_not_applicable() -> None:
    measures = {
        measure.code: measure for measure in SnapshotRepository.from_package_data().measures
    }
    profile = SystemProfile(
        "portal",
        "Portal",
        "Producción",
        dimensions=DimensionProfile(
            confidencialidad=_assessment(DimensionLevel.ALTO, "datos reservados"),
            disponibilidad=_assessment(DimensionLevel.BAJO, "tolerancia alta"),
        ),
        compliance_profiles=(ComplianceProfile("sector", excluded_measures=("op.acc.5",)),),
        active_compliance_profile="sector",
    )
    controls = resolve_compliance_profile(profile.compliance_profiles, "sector")
    scope = resolve_profile_scope(profile, controls)

    # mp.s.4 is "n.a." at bajo: reason preserves the evaluated system level and
    # cell, while required_level and required_reinforcements must stay empty.
    not_in_table = explain_profile_measure(measures["mp.s.4"], scope)
    check(not not_in_table.applicable)
    check(not_in_table.required_level is None)
    check(not_in_table.required_reinforcements == ())
    check(not_in_table.reason.basis == "dimension")
    check(not_in_table.reason.system_level is DimensionLevel.BAJO)
    check(not_in_table.reason.table_cell == "n.a.")

    # op.acc.5 carries reinforcements R2..R5 at alto, but when excluded by the
    # active compliance profile it must neither report a required level nor
    # demand reinforcements.
    excluded = explain_profile_measure(measures["op.acc.5"], scope)
    check(not excluded.applicable)
    check(excluded.required_level is None)
    check(excluded.required_reinforcements == ())
    check(excluded.reason.basis == "profile_exclusion")
    check(excluded.reason.system_level is DimensionLevel.ALTO)
    check(excluded.reason.table_cell == "+ [R2 o R3 o R4] + R5")

    # Without the exclusion, op.acc.5 remains applicable with its alto level
    # and reinforcements intact.
    plain_scope = resolve_profile_scope(profile, ResolvedComplianceProfile())
    applicable = explain_profile_measure(measures["op.acc.5"], plain_scope)
    check(applicable.applicable)
    check(applicable.required_level is DimensionLevel.ALTO)
    check({item.code for item in applicable.required_reinforcements} == {"R2", "R3", "R4", "R5"})
