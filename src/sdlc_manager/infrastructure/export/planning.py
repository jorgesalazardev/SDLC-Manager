"""Piezas comunes de los planificadores de Codex y Claude Code (SPEC-015)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Final

from ...domain.catalog import (
    PROFILE_PIECE,
    SKILL_PIECE,
    STEERING_PIECE,
    InclusionMode,
    Skill,
    Steering,
)
from .model import ExportItem, ExportSource, FileMode, ItemKind, Support
from .render import (
    PHASES_IGNORED,
    PROFILE_TITLE,
    SCRIPTS_NOT_EXPORTED,
    SKILL_FILE,
    generated_skill_name,
    on_demand_index,
    profile_lines,
    profile_steerings,
    provenance,
    realm_steerings,
    skill_document,
    source_label,
    steering_degradations,
    steering_skill_document,
)

NOTICE: Final = (
    "> Bloque generado por `sdlc-manager export`. No lo edites a mano: cambia el "
    "catalogo y vuelve a exportar."
)
ON_DEMAND_TITLE: Final = "## Bajo demanda"
CONDITIONAL_DEGRADATION: Final = "fileMatch como seccion condicional del bloque"
GENERATED_DEGRADATION: Final = "steering {mode} exportado como skill"
HOOK_TIMEOUT_SECONDS: Final = 30
HOOK_SOURCE: Final = "hook:context"
HOOK_NOTE: Final = (
    "El hook ejecuta sdlc-manager desde el PATH con el entorno del cliente: define ahi "
    "SDLC_MANAGER_CATALOG_PATHS (o instala con uv tool install) y usa --no-hooks si no aplica."
)


def project_steerings(source: ExportSource) -> list[Steering]:
    """Reglas de ambito mas las del perfil vinculado, sin repetir, ordenadas por id."""
    selected = {item.id: item for item in realm_steerings(source.catalog)}
    selected.update({item.id: item for item in profile_steerings(source.catalog, source.profile)})
    return [selected[key] for key in sorted(selected)]


def instructions_item(
    source: ExportSource,
    path: str,
    always: Sequence[Steering],
    conditional: Sequence[Steering],
    on_demand: Sequence[Steering],
    skills_dir: str,
    support: Support,
) -> ExportItem:
    """Bloque administrado de AGENTS.md o CLAUDE.md con perfil y reglas."""
    lines = [
        provenance(source.catalog, source.realm, None, None),
        "",
        "# SDLC Manager: reglas del catalogo",
        "",
        NOTICE,
    ]
    sources: list[str] = []
    degradations: list[str] = []
    if source.profile is not None:
        lines += [
            "",
            f"## {PROFILE_TITLE}: {source.profile.name}",
            "",
            *profile_lines(source.profile),
        ]
        sources.append(source_label(PROFILE_PIECE, source.profile.id))
    for steering in always:
        lines += ["", f"## {steering.title}", "", steering.body.strip()]
    for steering in conditional:
        patterns = ", ".join(f"`{item}`" for item in steering.file_match_pattern)
        lines += ["", f"## {steering.title} (solo al trabajar con {patterns})", ""]
        lines.append(steering.body.strip())
        degradations.append(
            f"{source_label(STEERING_PIECE, steering.id)}: {CONDITIONAL_DEGRADATION}"
        )
    if on_demand:
        lines += ["", ON_DEMAND_TITLE, "", *on_demand_index(on_demand, skills_dir)]
    for steering in (*always, *conditional, *on_demand):
        sources.append(source_label(STEERING_PIECE, steering.id))
        if steering.applies_to.phases:
            degradations.append(f"{source_label(STEERING_PIECE, steering.id)}: {PHASES_IGNORED}")
    if degradations and support is Support.NATIVE:
        support = Support.PARTIAL
    return ExportItem(
        path=path,
        payload="\n".join(lines),
        kind=ItemKind.CONTEXT,
        mode=FileMode.BLOCK,
        sources=tuple(sources),
        support=support,
        degradations=tuple(degradations),
    )


def skill_item(source: ExportSource, skill: Skill, skills_dir: str, support: Support) -> ExportItem:
    return ExportItem(
        path=f"{skills_dir}/{skill.name}/{SKILL_FILE}",
        payload=skill_document(source, skill),
        kind=ItemKind.CONTEXT,
        mode=FileMode.FILE,
        sources=(source_label(SKILL_PIECE, skill.name),),
        support=Support.PARTIAL if skill.has_scripts and support is Support.NATIVE else support,
        degradations=(SCRIPTS_NOT_EXPORTED,) if skill.has_scripts else (),
    )


def steering_skill_item(
    source: ExportSource, steering: Steering, skills_dir: str, *, claude: bool = False
) -> ExportItem:
    """Steering manual o auto como skill: el cliente no tiene esos modos (PARTIAL)."""
    degradation = GENERATED_DEGRADATION.format(mode=steering.inclusion.value)
    return ExportItem(
        path=f"{skills_dir}/{generated_skill_name(steering)}/{SKILL_FILE}",
        payload=steering_skill_document(
            source, steering, manual_only=claude and steering.inclusion is InclusionMode.MANUAL
        ),
        kind=ItemKind.CONTEXT,
        mode=FileMode.FILE,
        sources=(source_label(STEERING_PIECE, steering.id),),
        support=Support.PARTIAL,
        degradations=(degradation, *steering_degradations(steering)),
    )
