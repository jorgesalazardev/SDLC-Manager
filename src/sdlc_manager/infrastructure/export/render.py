"""Seleccion y render comun a los planificadores (SPEC-015).

Solo se exporta lo aprobado (D-33): steerings, skills y el perfil vinculado con
status approved. Cada archivo registra el ambito y el catalogo de origen, sin rutas
absolutas (Requirement 2.6). Los valores del front matter se escriben como JSON, que
es YAML valido y no permite inyectar claves ni saltos de linea.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from typing import Final

from ...domain.catalog import (
    PROFILE_PIECE,
    SKILL_PIECE,
    STEERING_PIECE,
    Catalog,
    InclusionMode,
    Realm,
    Skill,
    StackProfile,
    Steering,
)
from .model import ExportSource
from .primitives import MANAGED_MARKER

SKILL_FILE: Final = "SKILL.md"
GENERATED_SKILL_PREFIX: Final = "steering-"
MAX_SKILL_NAME: Final = 64
PHASES_IGNORED: Final = "applies_to.phases no se traduce: el cliente no filtra por fase"
SCRIPTS_NOT_EXPORTED: Final = "scripts/ del skill no se exporta: solo SKILL.md"
HOOK_COMMAND: Final = "sdlc-manager context --project-root . --phase {phase} --format hook"
PROFILE_TITLE: Final = "Perfil de stack"


def source_label(piece: str, key: str) -> str:
    return f"{piece}:{key}"


def provenance(catalog: Catalog, realm: Realm, piece: str | None, key: str | None) -> str:
    """Comentario con marcador, ambito y catalogo de origen; nunca rutas."""
    fields = [MANAGED_MARKER, f"realm={realm.identity}"]
    if piece and key:
        fields.append(f"catalog={catalog.origin(piece, key) or 'desconocido'}")
        fields.append(f"source={source_label(piece, key)}")
    else:
        fields.append(f"catalogs={','.join(catalog.catalog_ids)}")
    return f"<!-- {' '.join(fields)} -->"


def front_matter(fields: Iterable[tuple[str, object]]) -> str:
    lines = [f"{key}: {_yaml_value(value)}" for key, value in fields if value is not None]
    return "---\n" + "\n".join(lines) + "\n---\n"


def _yaml_value(value: object) -> str:
    if isinstance(value, InclusionMode):
        return value.value
    return json.dumps(value, ensure_ascii=False)


# Seleccion ---------------------------------------------------------------------------


def realm_steerings(catalog: Catalog) -> list[Steering]:
    """Reglas de ambito: aprobadas y sin filtro de perfil."""
    return sorted(
        (item for item in catalog.approved_steerings() if not item.applies_to.profiles),
        key=lambda item: item.id,
    )


def profile_steerings(catalog: Catalog, profile: StackProfile | None) -> list[Steering]:
    """Reglas del proyecto: aprobadas y filtradas por el perfil vinculado."""
    if profile is None:
        return []
    return sorted(
        (item for item in catalog.approved_steerings() if profile.id in item.applies_to.profiles),
        key=lambda item: item.id,
    )


def approved_skills(catalog: Catalog) -> list[Skill]:
    return sorted(catalog.approved_skills(), key=lambda item: item.name)


def steering_degradations(steering: Steering) -> tuple[str, ...]:
    return (PHASES_IGNORED,) if steering.applies_to.phases else ()


def generated_skill_name(steering: Steering) -> str:
    """Nombre de skill (Agent Skills) para un steering manual o auto."""
    return re.sub("-+", "-", GENERATED_SKILL_PREFIX + steering.id)[:MAX_SKILL_NAME].rstrip("-")


def hook_command(source: ExportSource) -> str:
    # La fase ya se valido con el patron de TaskContextInput: no hay inyeccion de shell.
    # Realm.identity y catalog_ids solo admiten identificadores validados del catalogo.
    return (
        HOOK_COMMAND.format(phase=source.options.hook_phase)
        + f" --expect-realm={source.realm.identity}"
        + "".join(f" --expect-catalog={key}" for key in source.catalog.catalog_ids)
    )


# Render -------------------------------------------------------------------------------


def steering_body(source: ExportSource, steering: Steering) -> str:
    """Encabezado de procedencia, titulo y cuerpo del steering."""
    marker = provenance(source.catalog, source.realm, STEERING_PIECE, steering.id)
    return f"{marker}\n\n# {steering.title}\n\n{steering.body.strip()}\n"


def skill_document(source: ExportSource, skill: Skill) -> str:
    """SKILL.md con el front matter estandar y metadata.status (Agent Skills)."""
    header = front_matter(
        (
            ("name", skill.name),
            ("description", skill.description),
            ("license", skill.license),
            ("compatibility", skill.compatibility),
            ("allowed-tools", skill.allowed_tools),
            ("metadata", dict(skill.metadata) or None),
        )
    )
    marker = provenance(source.catalog, source.realm, SKILL_PIECE, skill.name)
    return f"{header}{marker}\n\n{skill.body.strip()}\n"


def steering_skill_document(
    source: ExportSource, steering: Steering, *, manual_only: bool = False
) -> str:
    """Skill generado desde un steering manual o auto (degradacion PARTIAL)."""
    header = front_matter(
        (
            ("name", generated_skill_name(steering)),
            ("disable-model-invocation", True if manual_only else None),
            ("description", steering.description or steering.title),
            ("metadata", {"status": steering.status.value, "source": steering.id}),
        )
    )
    return header + steering_body(source, steering)


def profile_lines(profile: StackProfile) -> list[str]:
    """Perfil de stack en Markdown, sin rutas ni datos fuera del catalogo."""
    language = profile.language.name
    if profile.language.version:
        language += f" {profile.language.version}"
    pairs = (
        ("Lenguaje", language),
        ("Frameworks", ", ".join(profile.frameworks)),
        ("Build", profile.build),
        ("Pruebas", ", ".join(profile.testing)),
        ("CI", profile.ci),
        ("Nube", profile.cloud),
    )
    lines = [f"- {label}: {value}" for label, value in pairs if value]
    lines += [f"- Preferir: {item}" for item in profile.preferences]
    lines += [f"- Evitar: {item}" for item in profile.avoid]
    return lines


def profile_body(source: ExportSource, profile: StackProfile) -> str:
    marker = provenance(source.catalog, source.realm, PROFILE_PIECE, profile.id)
    lines = "\n".join(profile_lines(profile))
    return f"{marker}\n\n# {PROFILE_TITLE}: {profile.name}\n\n{lines}\n"


def on_demand_index(steerings: Iterable[Steering], skills_dir: str) -> list[str]:
    """Indice de steerings manual o auto exportados como skills."""
    return [
        f"- `{generated_skill_name(item)}` ({skills_dir}): {item.description or item.title}"
        for item in steerings
    ]


def split_by_mode(steerings: Iterable[Steering]) -> dict[InclusionMode, list[Steering]]:
    grouped: dict[InclusionMode, list[Steering]] = {mode: [] for mode in InclusionMode}
    for item in steerings:
        grouped[item.inclusion].append(item)
    return grouped
