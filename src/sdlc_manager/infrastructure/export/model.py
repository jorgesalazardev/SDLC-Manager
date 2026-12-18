"""Modelo del plan de exportacion nativa (SPEC-015).

Un planificador por cliente traduce el catalogo del ambito activo a un ExportPlan; el
exportador lo compara con el destino y lo aplica con las primitivas seguras.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from pydantic import TypeAdapter, ValidationError

from ...application.task_context_schemas import PhaseName
from ...domain.catalog import Catalog, Realm, StackProfile
from ...domain.errors import ErrorCode, SdlcError

DEFAULT_HOOK_PHASE = "development"
_PHASE: TypeAdapter[str] = TypeAdapter(PhaseName)


class ExportClient(StrEnum):
    KIRO = "kiro"
    CODEX = "codex"
    CLAUDE_CODE = "claude-code"


class ExportTarget(StrEnum):
    """Kiro admite los dos destinos; Codex y Claude Code solo el del proyecto."""

    GLOBAL = "global"
    WORKSPACE = "workspace"


class ItemKind(StrEnum):
    """Requirement 4.1: contexto (steering, skill, AGENTS.md) o activacion (hook)."""

    CONTEXT = "context"
    ACTIVATION = "activation"


class Support(StrEnum):
    """Soporte declarado; nunca equivale a validado en un cliente real (Requirement 4.3)."""

    NATIVE = "NATIVE"
    PARTIAL = "PARTIAL"
    NOT_VERIFIED = "NOT_VERIFIED"


class FileMode(StrEnum):
    """Como se administra el archivo: completo, bloque delimitado o entradas de hooks."""

    FILE = "file"
    BLOCK = "block"
    JSON_HOOKS = "json-hooks"


class Action(StrEnum):
    CREATE = "create"
    UPDATE = "update"
    UNCHANGED = "unchanged"
    REMOVE = "remove"
    CONFLICT = "conflict"


@dataclass(frozen=True, slots=True)
class ExportItem:
    """Un archivo (o la parte administrada de un archivo) del destino.

    path es relativa a la raiz del destino, en formato POSIX. payload es la parte
    administrada: el archivo completo, el cuerpo del bloque o el JSON canonico de hooks.
    """

    path: str
    payload: str
    kind: ItemKind
    mode: FileMode
    sources: tuple[str, ...]
    support: Support = Support.NATIVE
    degradations: tuple[str, ...] = ()
    max_bytes: int | None = None


@dataclass(frozen=True, slots=True)
class ExportPlan:
    client: ExportClient
    target: ExportTarget
    items: tuple[ExportItem, ...]
    warnings: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()
    # Rutas que el cliente administra en este destino: exactas o prefijos con "/".
    scope: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ExportOptions:
    """Opciones del CLI. cli_fallback solo aplica a Kiro (Requirement 3.2)."""

    cli_fallback: bool = False
    hooks: bool = True
    hook_phase: str = DEFAULT_HOOK_PHASE
    include_global_content: bool = False

    def __post_init__(self) -> None:
        # La fase viaja dentro del comando del hook: mismo patron que TaskContextInput.
        try:
            _PHASE.validate_python(self.hook_phase)
        except ValidationError as error:
            raise SdlcError(
                ErrorCode.INVALID_ARGUMENT, "hook_phase: formato no permitido"
            ) from error


@dataclass(frozen=True, slots=True)
class ExportSource:
    """Entrada de un planificador: catalogo de un ambito y perfil del proyecto."""

    catalog: Catalog
    realm: Realm
    profile: StackProfile | None
    options: ExportOptions
