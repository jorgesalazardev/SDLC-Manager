"""Planificador de Kiro: destino global (~/.kiro) y workspace (<repo>/.kiro).

Reglas de ambito (steerings sin filtro de perfil), skills y el hook de contexto van al
destino global; el perfil vinculado y los steerings de ese perfil, al workspace, que
gana en caso de conflicto. Asi los hooks no se duplican entre destinos (design.md).
"""

from __future__ import annotations

import json
from typing import Final

from ...domain.catalog import PROFILE_PIECE, STEERING_PIECE, InclusionMode, StackProfile, Steering
from .model import (
    ExportClient,
    ExportItem,
    ExportPlan,
    ExportSource,
    ExportTarget,
    FileMode,
    ItemKind,
    Support,
)
from .planning import HOOK_NOTE, HOOK_SOURCE, HOOK_TIMEOUT_SECONDS, skill_item
from .primitives import MANAGED_MARKER
from .render import (
    approved_skills,
    front_matter,
    hook_command,
    profile_body,
    profile_steerings,
    realm_steerings,
    source_label,
    steering_body,
    steering_degradations,
)

WORKSPACE_DIR: Final = ".kiro"
GLOBAL_SCOPE: Final = ("steering/", "skills/", "hooks/")
WORKSPACE_SCOPE: Final = tuple(f"{WORKSPACE_DIR}/{part}" for part in GLOBAL_SCOPE)
PROFILE_STEERING_ID: Final = "sdlc-stack-profile"
HOOK_FILE: Final = "sdlc-manager-context.json"
INCLUSION: Final = "inclusion"
CLI_FALLBACK: Final = "respaldo CLI: inclusion always en lugar de {mode}"
RESOURCES: Final = (
    "file://~/.kiro/steering/**/*.md",
    "file://.kiro/steering/**/*.md",
    "skill://~/.kiro/skills/**/SKILL.md",
    "skill://.kiro/skills/**/SKILL.md",
)
NOTES: Final = (
    "Los agentes personalizados de Kiro solo cargan steerings y skills declarados en "
    "resources: " + ", ".join(RESOURCES),
    "Steerings y skills son contexto: no bloquean acciones. El hook solo entrega contexto.",
    "Kiro Crew: los modos fileMatch, manual y auto y los hooks globales estan sin "
    "verificar (NOT_VERIFIED) hasta la sesion real de validacion.",
)
PROFILE_NOT_BOUND: Final = (
    "PROFILE_NOT_BOUND: el proyecto no tiene un perfil aprobado vinculado del mismo "
    "ambito; no se incluyen reglas de perfil (catalog bind)"
)


def plan_kiro(source: ExportSource, target: ExportTarget) -> ExportPlan:
    catalog = source.catalog
    items: list[ExportItem] = []
    warnings: list[str] = []
    workspace = target is ExportTarget.WORKSPACE
    prefix = f"{WORKSPACE_DIR}/" if workspace else ""
    include_base = not workspace or source.options.include_global_content
    steerings = realm_steerings(catalog) if include_base else []
    if include_base:
        items += [
            skill_item(source, skill, prefix + "skills", Support.NATIVE)
            for skill in approved_skills(catalog)
        ]
        if source.options.hooks:
            items.append(_hook_item(source, prefix))
    if workspace:
        steerings += profile_steerings(catalog, source.profile)
        if source.profile is None:
            warnings.append(PROFILE_NOT_BOUND)
        else:
            items.append(_profile_item(source, source.profile, prefix))
    items += [_steering_item(source, steering, prefix) for steering in steerings]
    return ExportPlan(
        client=ExportClient.KIRO,
        target=target,
        items=tuple(items),
        warnings=tuple(warnings),
        scope=GLOBAL_SCOPE if target is ExportTarget.GLOBAL else WORKSPACE_SCOPE,
        notes=(*NOTES, HOOK_NOTE) if source.options.hooks and include_base else NOTES,
    )


def _steering_item(source: ExportSource, steering: Steering, prefix: str) -> ExportItem:
    inclusion = steering.inclusion
    degradations = list(steering_degradations(steering))
    support = Support.PARTIAL if degradations else Support.NATIVE
    if source.options.cli_fallback and inclusion in (InclusionMode.FILE_MATCH, InclusionMode.AUTO):
        degradations.append(CLI_FALLBACK.format(mode=inclusion.value))
        inclusion = InclusionMode.ALWAYS
        support = Support.PARTIAL
    fields: list[tuple[str, object]] = [(INCLUSION, inclusion)]
    if inclusion is InclusionMode.FILE_MATCH:
        fields.append(("fileMatchPattern", list(steering.file_match_pattern)))
    elif inclusion is InclusionMode.AUTO:
        fields += [("name", steering.name), ("description", steering.description)]
    return ExportItem(
        path=f"{prefix}steering/{steering.id}.md",
        # Kiro exige el front matter en la primera linea.
        payload=front_matter(fields) + steering_body(source, steering),
        kind=ItemKind.CONTEXT,
        mode=FileMode.FILE,
        sources=(source_label(STEERING_PIECE, steering.id),),
        support=support,
        degradations=tuple(degradations),
    )


def _profile_item(source: ExportSource, profile: StackProfile, prefix: str) -> ExportItem:
    return ExportItem(
        path=f"{prefix}steering/{PROFILE_STEERING_ID}.md",
        payload=front_matter(((INCLUSION, InclusionMode.ALWAYS),)) + profile_body(source, profile),
        kind=ItemKind.CONTEXT,
        mode=FileMode.FILE,
        sources=(source_label(PROFILE_PIECE, profile.id),),
    )


def _hook_item(source: ExportSource, prefix: str) -> ExportItem:
    document = {
        "version": "v1",
        "hooks": [
            {
                "name": "sdlc-manager-context",
                "description": (
                    f"{MANAGED_MARKER} realm={source.realm.identity}: entrega el contexto "
                    "de la tarea al iniciar la sesion; no bloquea acciones."
                ),
                "trigger": "SessionStart",
                "action": {"type": "command", "command": hook_command(source)},
                "timeout": HOOK_TIMEOUT_SECONDS,
                "enabled": True,
            }
        ],
    }
    return ExportItem(
        path=f"{prefix}hooks/{HOOK_FILE}",
        payload=json.dumps(document, indent=2, ensure_ascii=False) + "\n",
        kind=ItemKind.ACTIVATION,
        mode=FileMode.FILE,
        sources=(HOOK_SOURCE,),
        support=Support.NOT_VERIFIED,
    )
