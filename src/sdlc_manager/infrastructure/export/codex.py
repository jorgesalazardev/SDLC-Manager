"""Planificador de Codex: solo el destino del proyecto (no escribe en alcance de usuario).

- Bloque administrado en AGENTS.md con el perfil, los steerings always y los fileMatch
  como secciones condicionales (PARTIAL); Codex limita AGENTS.md a 32 KiB combinados.
- Skills en .agents/skills/; los steerings manual y auto, como skills generados.
- Hook SessionStart en .codex/hooks.json; Codex confia cada hook por huella.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Final

from ...domain.catalog import InclusionMode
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
from .planning import (
    HOOK_NOTE,
    HOOK_SOURCE,
    HOOK_TIMEOUT_SECONDS,
    instructions_item,
    project_steerings,
    skill_item,
    steering_skill_item,
)
from .primitives import HOOK_LABEL, MANAGED_MARKER, canonical_hooks
from .render import approved_skills, generated_skill_name, hook_command, split_by_mode

AGENTS_FILE: Final = "AGENTS.md"
SKILLS_DIR: Final = ".agents/skills"
HOOKS_FILE: Final = ".codex/hooks.json"
AGENTS_MAX_BYTES: Final = 32 * 1024
NOTES: Final = (
    "Codex confia cada hook por su huella: tras exportar o cambiar el hook, vuelve a "
    "confiarlo; mientras tanto Codex lo omite.",
    "La visibilidad de prompts MCP se verifica en sesion real; los skills viajan como archivos.",
    "Se valida el limite predeterminado en la raiz. AGENTS.override.md, instrucciones "
    "anidadas y project_doc_max_bytes del cliente pueden cambiar el contexto efectivo.",
    "AGENTS.md es contexto: no bloquea acciones. El hook solo entrega contexto.",
)


def plan_codex(source: ExportSource, target: ExportTarget) -> ExportPlan:
    grouped = split_by_mode(project_steerings(source))
    on_demand = [*grouped[InclusionMode.MANUAL], *grouped[InclusionMode.AUTO]]
    block = instructions_item(
        source,
        AGENTS_FILE,
        grouped[InclusionMode.ALWAYS],
        grouped[InclusionMode.FILE_MATCH],
        on_demand,
        SKILLS_DIR,
        Support.NATIVE,
    )
    items = [replace(block, max_bytes=AGENTS_MAX_BYTES)]
    items += [
        skill_item(source, skill, SKILLS_DIR, Support.NATIVE)
        for skill in approved_skills(source.catalog)
    ]
    items += [steering_skill_item(source, steering, SKILLS_DIR) for steering in on_demand]
    for steering in grouped[InclusionMode.MANUAL]:
        items.append(
            ExportItem(
                path=f"{SKILLS_DIR}/{generated_skill_name(steering)}/agents/openai.yaml",
                payload=(
                    f"# {MANAGED_MARKER} realm={source.realm.identity} "
                    f"catalog={source.catalog.origin('steering', steering.id)}\n"
                    "policy:\n  allow_implicit_invocation: false\n"
                ),
                kind=ItemKind.CONTEXT,
                mode=FileMode.FILE,
                sources=(f"steering:{steering.id}",),
            )
        )
    if source.options.hooks:
        items.append(_hook_item(source))
    notes = (*NOTES, HOOK_NOTE) if source.options.hooks else NOTES
    return ExportPlan(
        client=ExportClient.CODEX,
        target=target,
        items=tuple(items),
        notes=notes,
        scope=(AGENTS_FILE, f"{SKILLS_DIR}/", HOOKS_FILE),
    )


def _hook_item(source: ExportSource) -> ExportItem:
    entry = {
        "hooks": [
            {
                "type": "command",
                "command": hook_command(source),
                "statusMessage": HOOK_LABEL,
                "timeout": HOOK_TIMEOUT_SECONDS,
            }
        ]
    }
    return ExportItem(
        path=HOOKS_FILE,
        payload=canonical_hooks({"SessionStart": [entry]}),
        kind=ItemKind.ACTIVATION,
        mode=FileMode.JSON_HOOKS,
        sources=(HOOK_SOURCE,),
        support=Support.NOT_VERIFIED,
    )
