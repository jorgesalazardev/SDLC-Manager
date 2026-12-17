"""Planificador de Claude Code (NOT_VERIFIED hasta una sesion real; sin licencia aun).

- Bloque administrado en CLAUDE.md (Claude Code lee AGENTS.md solo si no hay CLAUDE.md).
  Usa marcadores propios: convive con el bloque de `integrations install claude-code`.
- Steerings fileMatch como reglas en .claude/rules/<id>.md con `paths:`.
- Skills en .claude/skills/; los steerings manual y auto, como skills generados.
- Los hooks de Claude Code los instala `integrations install claude-code`.
"""

from __future__ import annotations

from typing import Final

from ...domain.catalog import STEERING_PIECE, InclusionMode, Steering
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
from .planning import instructions_item, project_steerings, skill_item, steering_skill_item
from .render import (
    approved_skills,
    front_matter,
    source_label,
    split_by_mode,
    steering_body,
    steering_degradations,
)

CLAUDE_FILE: Final = "CLAUDE.md"
RULES_DIR: Final = ".claude/rules"
SKILLS_DIR: Final = ".claude/skills"
NOTES: Final = (
    "Claude Code: formatos documentados pero sin sesion real (NOT_VERIFIED).",
    "Los hooks de Claude Code se instalan con integrations install claude-code.",
    "CLAUDE.md, reglas y skills son contexto: no bloquean acciones.",
)


def plan_claude(source: ExportSource, target: ExportTarget) -> ExportPlan:
    grouped = split_by_mode(project_steerings(source))
    on_demand = [*grouped[InclusionMode.MANUAL], *grouped[InclusionMode.AUTO]]
    items = [
        instructions_item(
            source,
            CLAUDE_FILE,
            grouped[InclusionMode.ALWAYS],
            (),
            on_demand,
            SKILLS_DIR,
            Support.NOT_VERIFIED,
        )
    ]
    items += [_rule_item(source, steering) for steering in grouped[InclusionMode.FILE_MATCH]]
    items += [
        skill_item(source, skill, SKILLS_DIR, Support.NOT_VERIFIED)
        for skill in approved_skills(source.catalog)
    ]
    items += [
        steering_skill_item(source, steering, SKILLS_DIR, claude=True) for steering in on_demand
    ]
    return ExportPlan(
        client=ExportClient.CLAUDE_CODE,
        target=target,
        items=tuple(items),
        notes=NOTES,
        scope=(CLAUDE_FILE, f"{RULES_DIR}/", f"{SKILLS_DIR}/"),
    )


def _rule_item(source: ExportSource, steering: Steering) -> ExportItem:
    header = front_matter((("paths", list(steering.file_match_pattern)),))
    return ExportItem(
        path=f"{RULES_DIR}/{steering.id}.md",
        payload=header + steering_body(source, steering),
        kind=ItemKind.CONTEXT,
        mode=FileMode.FILE,
        sources=(source_label(STEERING_PIECE, steering.id),),
        support=Support.NOT_VERIFIED,
        degradations=steering_degradations(steering),
    )
