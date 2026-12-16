"""Contrato de get_task_context y sdlc-manager context (SPEC-014, Requirement 3)."""

from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from .schemas import UuidInput, check_relative_paths

SCHEMA_VERSION = "1.0"
DEFAULT_MAX_CHARS = 6000
MIN_MAX_CHARS = 500
MAX_MAX_CHARS = 20000
MAX_FILES = 200
MAX_TASK_CHARS = 2000
MAX_REQUESTED = 50

# Etapa del workflow o evento del SDLC (D-18); se valida contra el workflow al componer.
PhaseName = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_-]{0,79}$")]
RequestedId = Annotated[str, StringConstraints(pattern=r"^[a-z0-9-]{1,64}$")]


class TaskContextInput(BaseModel):
    """Entrada de la herramienta y del CLI. Las rutas no se leen: solo se comparan."""

    model_config = ConfigDict(strict=True, extra="forbid")

    project_id: UuidInput | None = None
    phase: PhaseName
    files: list[str] = Field(default_factory=list, max_length=MAX_FILES)
    event: str | None = Field(default=None, min_length=1, max_length=80)
    task: str | None = Field(default=None, max_length=MAX_TASK_CHARS)
    include_manual: list[RequestedId] = Field(default_factory=list, max_length=MAX_REQUESTED)
    max_chars: int = Field(default=DEFAULT_MAX_CHARS, ge=MIN_MAX_CHARS, le=MAX_MAX_CHARS)

    @field_validator("files")
    @classmethod
    def validate_files(cls, files: list[str]) -> list[str]:
        return check_relative_paths(files)


class _Output(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Origin(_Output):
    """De donde sale un elemento y por que se incluyo."""

    catalog_id: str | None = None
    version: str | None = None
    matched_by: str


class RealmItem(_Output):
    kind: str
    organization_id: str | None = None


class ProfileItem(_Output):
    id: str
    name: str
    language: str
    language_version: str | None = None
    frameworks: tuple[str, ...] = ()
    build: str | None = None
    testing: tuple[str, ...] = ()
    ci: str | None = None
    cloud: str | None = None
    preferences: tuple[str, ...] = ()
    avoid: tuple[str, ...] = ()
    origin: Origin


class SteeringItem(_Output):
    id: str
    title: str
    inclusion: str
    body: str
    origin: Origin


class RuleItem(_Output):
    id: str
    name: str
    severity: str
    action: str
    target_gate: str | None = None
    description: str
    origin: Origin


class PracticeItem(_Output):
    id: str
    title: str
    intervention_message: str
    severity: str
    origin: Origin


class ExperienceItem(_Output):
    id: str
    title: str
    lesson_learned: str
    solution: str
    component: str | None = None
    origin: Origin


class SkillItem(_Output):
    id: str
    description: str
    prompt: str
    origin: Origin


class GateItem(_Output):
    code: str
    required: bool
    checks: tuple[str, ...] = ()
    origin: Origin


class OmittedItem(_Output):
    piece: str
    id: str


class ContextWarning(_Output):
    code: str
    piece: str
    message: str


class TaskContext(_Output):
    schema_version: str = SCHEMA_VERSION
    project_id: str
    phase: str
    event: str | None = None
    realm: RealmItem | None = None
    profile: ProfileItem | None = None
    steerings: tuple[SteeringItem, ...] = ()
    rules: tuple[RuleItem, ...] = ()
    practices: tuple[PracticeItem, ...] = ()
    experiences: tuple[ExperienceItem, ...] = ()
    skills: tuple[SkillItem, ...] = ()
    gates: tuple[GateItem, ...] = ()
    truncated: bool = False
    omitted: tuple[OmittedItem, ...] = ()
    warnings: tuple[ContextWarning, ...] = ()
