"""Compositor de get_task_context (SPEC-014).

Reune en una sola respuesta determinista y de solo lectura lo que aplica a una tarea:
perfil, steerings, reglas, practicas, experiencias, skills y gates. Reutiliza los
servicios existentes y el selector de SPEC-013; no duplica condiciones ni escribe en
SQLite. Un fallo de una pieza se informa en warnings, nunca como "sin reglas".
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from enum import IntEnum
from typing import Any
from uuid import UUID

from pydantic import BaseModel

from ...domain.catalog import (
    PROFILE_PIECE,
    SKILL_PIECE,
    STEERING_PIECE,
    Catalog,
    InclusionMode,
    Skill,
    StackProfile,
    Steering,
)
from ...domain.enums import SdlcEventType
from ...domain.errors import ErrorCode, SdlcError
from ...domain.events import normalize_event_name
from ...domain.ports.context_readers import ProjectConfigReader
from ...engines.steering_selector import SelectionContext, select
from ...engines.term_matcher import terms_of
from ..task_context_schemas import (
    ContextWarning,
    ExperienceItem,
    GateItem,
    OmittedItem,
    Origin,
    PracticeItem,
    ProfileItem,
    RealmItem,
    RuleItem,
    SkillItem,
    SteeringItem,
    TaskContext,
    TaskContextInput,
)
from .context_resolver import infer_component
from .sdlc_service import SdlcService
from .workflow_service import WorkflowService

logger = logging.getLogger(__name__)

MAX_EXPERIENCES = 5
BLOCK_ACTION = "block"
RULE_PIECE = "rule"
GATE_PIECE = "gate"
PRACTICE_PIECE = "practice"
EXPERIENCE_PIECE = "experience"
CATALOG_PIECE = "catalog"
BUDGET_EXCEEDED = "BUDGET_EXCEEDED"
# Agent Skills no tiene version en el front matter; se lee de metadata.version.
VERSION_KEY = "version"
_INVALID_CONFIGURED_ID = "El project_id de .sdlc-manager/config.json no es un UUID valido"
REQUESTED = "requested"
AUTO_TERMS = "auto_terms"
_EVENT_NAMES = frozenset(item.value for item in SdlcEventType)
# Orden de las piezas dentro de una misma prioridad (y en la salida).
_PIECE_ORDER = {
    RULE_PIECE: 0,
    GATE_PIECE: 1,
    PROFILE_PIECE: 2,
    STEERING_PIECE: 3,
    PRACTICE_PIECE: 4,
    EXPERIENCE_PIECE: 5,
    SKILL_PIECE: 6,
}


class Priority(IntEnum):
    """Requirement 4.3: se omite primero lo de mayor numero. MANDATORY nunca se omite."""

    MANDATORY = 1  # reglas BLOCK y gates
    PROFILE = 2
    ALWAYS = 3
    FILE_MATCH = 4  # tambien steerings pedidos en include_manual
    PRACTICE = 5  # practicas y reglas que no bloquean
    AUTO = 6
    EXPERIENCE = 7
    SKILL = 8


@dataclass(frozen=True, slots=True)
class _Entry:
    priority: Priority
    piece: str
    key: str
    item: BaseModel

    @property
    def order(self) -> tuple[int, int, str]:
        return (self.priority, _PIECE_ORDER[self.piece], self.key)


@dataclass(slots=True)
class _Collector:
    entries: list[_Entry] = field(default_factory=list)
    warnings: list[ContextWarning] = field(default_factory=list)

    def add(self, priority: Priority, piece: str, key: str, item: BaseModel) -> None:
        self.entries.append(_Entry(priority, piece, key, item))

    def warn(self, code: str, piece: str, message: str) -> None:
        self.warnings.append(ContextWarning(code=code, piece=piece, message=message))

    @contextmanager
    def guard(self, piece: str) -> Iterator[None]:
        """Requirement 2.3: el fallo de un motor queda en warnings y no corta el resto."""
        try:
            yield
        except SdlcError as error:
            self.warn(error.code.value, piece, error.message)
        except Exception:
            # La traza queda en stderr; el cliente recibe un mensaje estable, sin rutas.
            logger.exception("Fallo al componer la pieza %s del contexto", piece)
            self.warn(ErrorCode.INTERNAL_ERROR.value, piece, f"No fue posible obtener {piece}")


@dataclass(frozen=True, slots=True)
class _Task:
    """Entrada ya resuelta: proyecto, fase, evento y datos derivados de los archivos."""

    project_id: UUID
    phase: str
    event: str | None
    files: tuple[str, ...]
    component: str | None
    requested: frozenset[str]
    terms: frozenset[str]  # fase y tarea: steerings auto (D-44)
    task_terms: frozenset[str]  # solo la tarea: skills (D-45)


class TaskContextComposer:
    def __init__(
        self,
        service: SdlcService,
        workflows: WorkflowService,
        catalog: Catalog,
        project_config: ProjectConfigReader,
    ) -> None:
        self.service = service
        self.workflows = workflows
        self.catalog = catalog
        self.project_config = project_config

    def compose(self, request: TaskContextInput) -> TaskContext:
        project_id = self._project_id(request)
        # PROJECT_NOT_FOUND y WORKFLOW_NOT_FOUND son errores, no advertencias.
        workflow = self.workflows.get_for_project(project_id)
        stages = _stages_by_code(workflow)
        task = _Task(
            project_id=project_id,
            phase=_valid_phase(request.phase, stages),
            event=_resolve_event(request),
            files=tuple(request.files),
            component=infer_component(list(request.files)),
            requested=frozenset(request.include_manual),
            terms=terms_of(request.phase.replace("_", " "), request.task),
            task_terms=terms_of(request.task),
        )
        collector = _Collector()
        self._catalog_pieces(task, collector)
        with collector.guard(RULE_PIECE):
            self._rules(task, collector)
        with collector.guard(PRACTICE_PIECE):
            self._practices(task, collector)
        with collector.guard(EXPERIENCE_PIECE):
            self._experiences(task, collector)
        _gates(stages.get(task.phase), workflow, collector)
        header = {
            "project_id": str(project_id),
            "phase": task.phase,
            "event": task.event,
            "realm": _realm(self.catalog),
        }
        return _fit(header, collector, request.max_chars)

    def _project_id(self, request: TaskContextInput) -> UUID:
        if request.project_id is not None:
            return request.project_id
        # D-17: opcional si el proyecto declara su project_id en .sdlc-manager/config.json.
        configured = self.project_config.project_id()
        if configured is None:
            raise SdlcError(
                ErrorCode.INVALID_ARGUMENT,
                "project_id es obligatorio si el proyecto no declara project_id en "
                ".sdlc-manager/config.json",
            )
        project_id = _as_uuid(configured)
        if project_id is None:
            raise SdlcError(ErrorCode.INVALID_ARGUMENT, _INVALID_CONFIGURED_ID)
        return project_id

    def _catalog_pieces(self, task: _Task, collector: _Collector) -> None:
        if self.catalog.realm is None:
            collector.warn(
                "CATALOG_NOT_CONFIGURED",
                CATALOG_PIECE,
                "La instancia no tiene catalogo: no hay perfil, steerings ni skills",
            )
            return
        profile: StackProfile | None = None
        with collector.guard(PROFILE_PIECE):
            profile = self._profile(task, collector)
        with collector.guard(STEERING_PIECE):
            self._steerings(task, profile, collector)
        with collector.guard(SKILL_PIECE):
            self._skills(task, collector)
        self._unknown_requests(task, collector)

    def _profile(self, task: _Task, collector: _Collector) -> StackProfile | None:
        profile = self.project_config.bound_profile(self.catalog)
        if profile is None:
            collector.warn(
                "PROFILE_NOT_BOUND",
                PROFILE_PIECE,
                "El proyecto no tiene un perfil aprobado vinculado en este ambito",
            )
            return None
        # D-47: la vinculacion es del proyecto de la instancia; solo se usa si se
        # comprueba que es el mismo proyecto que se pide.
        problem = _binding_problem(self.project_config.project_id(), task.project_id)
        if problem is not None:
            collector.warn(problem[0], PROFILE_PIECE, problem[1])
            return None
        collector.add(Priority.PROFILE, PROFILE_PIECE, profile.id, self._profile_item(profile))
        return profile

    def _steerings(self, task: _Task, profile: StackProfile | None, collector: _Collector) -> None:
        selection = select(
            self.catalog.steerings.values(),
            SelectionContext(
                profile_id=profile.id if profile else None,
                phase=task.phase,
                files=task.files,
                requested=task.requested,
                terms=task.terms,
            ),
        )
        for steering in selection.included:
            matched_by = _steering_match(steering, task.requested)
            collector.add(
                _STEERING_PRIORITY[matched_by],
                STEERING_PIECE,
                steering.id,
                SteeringItem(
                    id=steering.id,
                    title=steering.title,
                    inclusion=steering.inclusion.value,
                    body=steering.body,
                    origin=self._origin(STEERING_PIECE, steering.id, steering.version, matched_by),
                ),
            )

    def _skills(self, task: _Task, collector: _Collector) -> None:
        for skill in self.catalog.approved_skills():
            matched_by = _skill_match(skill, task)
            if matched_by is None:
                continue
            collector.add(
                Priority.SKILL,
                SKILL_PIECE,
                skill.name,
                SkillItem(
                    id=skill.name,
                    description=skill.description,
                    prompt=skill.body,
                    origin=self._origin(
                        SKILL_PIECE, skill.name, skill.metadata.get(VERSION_KEY), matched_by
                    ),
                ),
            )

    def _unknown_requests(self, task: _Task, collector: _Collector) -> None:
        known = {item.name for item in self.catalog.approved_skills()}
        for steering in self.catalog.approved_steerings():
            known.update({steering.id, steering.name or steering.id})
        # D-33: no se distingue un borrador de un id inexistente.
        for name in sorted(task.requested - known):
            collector.warn(
                ErrorCode.CATALOG_NOT_FOUND.value,
                CATALOG_PIECE,
                f"No hay un steering ni un skill aprobado con id {name}",
            )

    def _rules(self, task: _Task, collector: _Collector) -> None:
        rules = self.service.get_applicable_rules(
            project_id=task.project_id,
            event=task.event or "",
            stage=task.phase,
            changed_files=list(task.files),
            component=task.component,
        )
        for rule in rules:
            blocking = str(rule["action"]).lower() == BLOCK_ACTION
            collector.add(
                Priority.MANDATORY if blocking else Priority.PRACTICE,
                RULE_PIECE,
                rule["id"],
                RuleItem(
                    id=rule["id"],
                    name=rule["name"],
                    severity=rule["severity"],
                    action=rule["action"],
                    target_gate=rule["target_gate"],
                    description=rule["description"],
                    origin=Origin(version=rule[VERSION_KEY], matched_by="policy"),
                ),
            )

    def _practices(self, task: _Task, collector: _Collector) -> None:
        # Mismo contexto que get_applicable_practices sin actor ni organizacion: solo
        # practicas globales y del proyecto (sin preferencias personales, D-08).
        context: dict[str, Any] = {
            "event": task.event,
            "stage": task.phase,
            "changed_files": list(task.files),
            "component": task.component,
            "project_id": str(task.project_id),
            "actor_id": None,
            "organization_id": None,
        }
        for practice in self.service.get_applicable_practices(context):
            collector.add(
                Priority.PRACTICE,
                PRACTICE_PIECE,
                str(practice.id),
                PracticeItem(
                    id=str(practice.id),
                    title=practice.title,
                    intervention_message=practice.intervention_message,
                    severity=practice.severity,
                    origin=Origin(matched_by="practice"),
                ),
            )

    def _experiences(self, task: _Task, collector: _Collector) -> None:
        if task.component is None:
            return
        found = self.service.search_experiences(
            component=task.component, project_id=task.project_id
        )
        # Las mas recientes primero; el id desempata para que el orden sea estable.
        found.sort(key=lambda item: str(item.id))
        found.sort(
            key=lambda item: item.created_at.isoformat() if item.created_at else "", reverse=True
        )
        for experience in found[:MAX_EXPERIENCES]:
            collector.add(
                Priority.EXPERIENCE,
                EXPERIENCE_PIECE,
                str(experience.id),
                ExperienceItem(
                    id=str(experience.id),
                    title=experience.title,
                    lesson_learned=experience.lesson_learned,
                    solution=experience.solution,
                    component=experience.component,
                    origin=Origin(matched_by="component"),
                ),
            )

    def _profile_item(self, profile: StackProfile) -> ProfileItem:
        return ProfileItem(
            id=profile.id,
            name=profile.name,
            language=profile.language.name,
            language_version=profile.language.version,
            frameworks=profile.frameworks,
            build=profile.build,
            testing=profile.testing,
            ci=profile.ci,
            cloud=profile.cloud,
            preferences=profile.preferences,
            avoid=profile.avoid,
            origin=self._origin(PROFILE_PIECE, profile.id, profile.version, "binding"),
        )

    def _origin(self, piece: str, key: str, version: str | None, matched_by: str) -> Origin:
        return Origin(
            catalog_id=self.catalog.origin(piece, key), version=version, matched_by=matched_by
        )


_STEERING_PRIORITY = {
    InclusionMode.ALWAYS.value: Priority.ALWAYS,
    InclusionMode.FILE_MATCH.value: Priority.FILE_MATCH,
    REQUESTED: Priority.FILE_MATCH,
    AUTO_TERMS: Priority.AUTO,
}


def _steering_match(steering: Steering, requested: frozenset[str]) -> str:
    if steering.inclusion in {InclusionMode.ALWAYS, InclusionMode.FILE_MATCH}:
        return steering.inclusion.value
    if {steering.id, steering.name} & requested:
        return REQUESTED
    return AUTO_TERMS


def _skill_match(skill: Skill, task: _Task) -> str | None:
    """Los skills se eligen como los steerings auto: por nombre pedido o por terminos."""
    if skill.name in task.requested:
        return REQUESTED
    if task.task_terms & terms_of(skill.name, skill.description):
        return AUTO_TERMS
    return None


def _binding_problem(configured: str | None, project_id: UUID) -> tuple[str, str] | None:
    """Motivo para no usar el perfil vinculado; None si es del mismo proyecto."""
    if configured is None:
        return (
            "PROFILE_PROJECT_UNVERIFIED",
            "La configuracion del proyecto no declara project_id; el perfil no se usa",
        )
    configured_id = _as_uuid(configured)
    if configured_id is None:
        return (ErrorCode.INVALID_ARGUMENT.value, _INVALID_CONFIGURED_ID)
    if configured_id != project_id:
        return (
            "PROFILE_PROJECT_MISMATCH",
            "La vinculacion de perfil pertenece a otro proyecto y no se usa",
        )
    return None


def _stages_by_code(workflow: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {stage["code"]: stage for stage in workflow["stages"]}


def _valid_phase(phase: str, stages: dict[str, dict[str, Any]]) -> str:
    # D-18: etapas del workflow del proyecto mas eventos de SdlcEventType.
    if phase in stages or phase in _EVENT_NAMES:
        return phase
    valid = ", ".join(sorted(stages) + sorted(_EVENT_NAMES))
    raise SdlcError(
        ErrorCode.INVALID_ARGUMENT,
        f"phase no reconocida; usa una etapa del workflow o un evento del SDLC: {valid}",
    )


def _resolve_event(request: TaskContextInput) -> str | None:
    if request.event is not None:
        event = normalize_event_name(request.event)
        if event not in _EVENT_NAMES:
            raise SdlcError(ErrorCode.INVALID_ARGUMENT, "event no es un evento del SDLC")
        return event
    if request.phase in _EVENT_NAMES:
        return request.phase
    if request.files:
        return SdlcEventType.FILE_CHANGED.value
    return None


def _gates(stage: dict[str, Any] | None, workflow: dict[str, Any], collector: _Collector) -> None:
    # Se listan los gates de la etapa; no se evaluan (evaluate_gate decide).
    for gate in (stage or {}).get("gates", []):
        if not gate["enabled"]:
            continue
        collector.add(
            Priority.MANDATORY,
            GATE_PIECE,
            gate["code"],
            GateItem(
                code=gate["code"],
                required=gate["required"],
                checks=tuple(gate["checks"]),
                origin=Origin(version=str(workflow[VERSION_KEY]), matched_by="stage"),
            ),
        )


def _realm(catalog: Catalog) -> RealmItem | None:
    if catalog.realm is None:
        return None
    return RealmItem(kind=catalog.realm.kind.value, organization_id=catalog.realm.organization_id)


def _as_uuid(value: str) -> UUID | None:
    try:
        return UUID(value)
    except ValueError:
        return None


def _fit(header: dict[str, Any], collector: _Collector, max_chars: int) -> TaskContext:
    """Requirement 4.3: omite por prioridad inversa hasta caber en max_chars."""
    kept = sorted(collector.entries, key=lambda entry: entry.order)
    omitted: list[OmittedItem] = []
    warnings = list(collector.warnings)
    context = _build(header, kept, omitted, warnings)
    while json_size(context) > max_chars and kept and kept[-1].priority > Priority.MANDATORY:
        entry = kept.pop()
        omitted.append(OmittedItem(piece=entry.piece, id=entry.key))
        context = _build(header, kept, omitted, warnings)
    if json_size(context) > max_chars:
        warnings.append(
            ContextWarning(
                code=BUDGET_EXCEEDED,
                piece=RULE_PIECE,
                message="Las reglas BLOCK y los gates superan max_chars y no se omiten",
            )
        )
        context = _build(header, kept, omitted, warnings)
    return context


def _build(
    header: dict[str, Any],
    kept: list[_Entry],
    omitted: list[OmittedItem],
    warnings: list[ContextWarning],
) -> TaskContext:
    pieces: dict[str, list[BaseModel]] = {piece: [] for piece in _PIECE_ORDER}
    for entry in kept:
        pieces[entry.piece].append(entry.item)
    profiles = pieces.pop(PROFILE_PIECE)
    return TaskContext.model_validate(
        {
            **header,
            "profile": profiles[0] if profiles else None,
            "steerings": pieces[STEERING_PIECE],
            "rules": pieces[RULE_PIECE],
            "practices": pieces[PRACTICE_PIECE],
            "experiences": pieces[EXPERIENCE_PIECE],
            "skills": pieces[SKILL_PIECE],
            "gates": pieces[GATE_PIECE],
            "truncated": bool(omitted) or any(w.code == BUDGET_EXCEEDED for w in warnings),
            "omitted": omitted,
            "warnings": warnings,
        }
    )


def json_size(context: TaskContext) -> int:
    """Caracteres del JSON compacto de la respuesta: la medida de max_chars."""
    return len(
        json.dumps(
            context.model_dump(mode="json"),
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
    )
