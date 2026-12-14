from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from ...domain.enums import ReviewStatus, WorkflowStatus
from ...domain.errors import ErrorCode, SdlcError
from ...domain.models import SdlcException, SdlcGate, SdlcStage, SdlcWorkflow
from ...domain.ports.repositories import ProjectRepository, WorkflowRepository
from ...domain.ports.unit_of_work import NullUnitOfWork, UnitOfWork

_INVALID_VALIDITY = "La vigencia de una excepcion debe ser una fecha ISO"


class WorkflowService:
    def __init__(
        self,
        workflows: WorkflowRepository,
        projects: ProjectRepository,
        unit_of_work: UnitOfWork | None = None,
    ) -> None:
        self.workflows = workflows
        self.projects = projects
        self.unit_of_work: UnitOfWork = unit_of_work or NullUnitOfWork()

    def get_for_project(self, project_id: UUID) -> dict[str, object]:
        project = self.projects.get(project_id)
        if project is None:
            raise SdlcError(ErrorCode.PROJECT_NOT_FOUND, "Proyecto no encontrado")
        workflow = self.workflows.get(project.workflow_id) if project.workflow_id else None
        if workflow is None:
            raise SdlcError(ErrorCode.WORKFLOW_NOT_FOUND, "El proyecto no tiene workflow asignado")
        return self.describe(workflow.id)

    def describe(self, workflow_id: UUID) -> dict[str, object]:
        workflow = self.workflows.get(workflow_id)
        if workflow is None:
            raise SdlcError(ErrorCode.WORKFLOW_NOT_FOUND, "Workflow no encontrado")
        stages = self.workflows.list_stages(workflow.id)
        gates = self.workflows.list_gates(workflow.id)
        exceptions = self.workflows.list_exceptions(workflow.id)
        gates_by_stage: dict[UUID, list[SdlcGate]] = {}
        for gate in gates:
            gates_by_stage.setdefault(gate.stage_id, []).append(gate)
        return {
            "id": str(workflow.id),
            "code": workflow.code,
            "name": workflow.name,
            "version": workflow.version,
            "status": workflow.status.value,
            "source": workflow.source,
            "stages": [
                {
                    "id": str(stage.id),
                    "code": stage.code,
                    "name": stage.name,
                    "description": stage.description,
                    "order": stage.order,
                    "required": stage.required,
                    "gates": [
                        {
                            "id": str(gate.id),
                            "code": gate.code,
                            "name": gate.name,
                            "required": gate.required,
                            "checks": gate.checks,
                            "conditions": gate.conditions,
                            "enabled": gate.enabled,
                        }
                        for gate in gates_by_stage.get(stage.id, [])
                    ],
                }
                for stage in stages
            ],
            "exceptions": [
                {
                    "id": str(item.id),
                    "gate_code": item.gate_code,
                    "code": item.code,
                    "reason": item.reason,
                    "condition": item.condition,
                    "status": item.status.value,
                    "approved_by": item.approved_by,
                    "approved_at": item.approved_at.isoformat() if item.approved_at else None,
                    "responsible": item.responsible,
                    "valid_from": item.valid_from.isoformat() if item.valid_from else None,
                    "valid_until": item.valid_until.isoformat() if item.valid_until else None,
                    "approval_source": item.approval_source,
                    "approval_reference": item.approval_reference,
                }
                for item in exceptions
            ],
        }

    def customize(
        self,
        project_id: UUID,
        name: str,
        version: str,
        stages: list[dict[str, Any]],
        exceptions: list[dict[str, Any]] | None = None,
    ) -> dict[str, object]:
        # D-26: validar antes de la primera escritura para responder INVALID_ARGUMENT.
        self._validate_customization(stages, exceptions or [])
        with self.unit_of_work.transaction():
            project = self.projects.get(project_id)
            if project is None:
                raise SdlcError(ErrorCode.PROJECT_NOT_FOUND, "Proyecto no encontrado")
            if project.workflow_id is None:
                raise SdlcError(
                    ErrorCode.WORKFLOW_NOT_FOUND, "El proyecto no tiene workflow asignado"
                )
            source = self.workflows.get(project.workflow_id)
            if source is None:
                raise SdlcError(ErrorCode.WORKFLOW_NOT_FOUND, "Workflow de origen no encontrado")
            workflow = self.workflows.save_workflow(
                SdlcWorkflow(
                    id=uuid4(),
                    code=f"{source.code}-{project_id.hex[:8]}",
                    name=name,
                    version=version,
                    status=WorkflowStatus.DRAFT,
                    source=f"derived:{source.id}",
                )
            )
            for position, data in enumerate(stages, start=1):
                stage = self.workflows.save_stage(
                    SdlcStage(
                        id=uuid4(),
                        workflow_id=workflow.id,
                        code=str(data["code"]),
                        name=str(data["name"]),
                        description=str(data.get("description", "")),
                        order=int(data.get("order", position)),
                        required=bool(data.get("required", True)),
                    )
                )
                for gate_data in data.get("gates", []):
                    self.workflows.save_gate(
                        SdlcGate(
                            id=uuid4(),
                            stage_id=stage.id,
                            code=str(gate_data["code"]),
                            name=str(gate_data["name"]),
                            required=bool(gate_data.get("required", True)),
                            checks=[str(item) for item in gate_data.get("checks", [])],
                            conditions=gate_data.get("conditions", {}),
                            enabled=bool(gate_data.get("enabled", True)),
                        )
                    )
            for exception_data in exceptions or []:
                valid_from = self._parse_datetime(exception_data.get("valid_from"))
                valid_until = self._parse_datetime(exception_data.get("valid_until"))
                self.workflows.save_exception(
                    SdlcException(
                        id=uuid4(),
                        workflow_id=workflow.id,
                        gate_code=str(exception_data["gate_code"]),
                        code=str(exception_data["code"]),
                        reason=str(exception_data["reason"]),
                        condition=exception_data.get("condition", {}),
                        status=ReviewStatus.PENDING,
                        responsible=exception_data.get("responsible"),
                        valid_from=valid_from,
                        valid_until=valid_until,
                        approval_source=exception_data.get("approval_source"),
                        approval_reference=exception_data.get("approval_reference"),
                    )
                )
            self.projects.save(replace(project, workflow_id=workflow.id))
            return self.describe(workflow.id)

    @classmethod
    def _validate_customization(cls, stages: list[Any], exceptions: list[Any]) -> None:
        """Comprueba campos obligatorios; el mensaje nombra la posicion, nunca el valor."""
        for stage_index, stage in enumerate(stages):
            stage_path = f"stages[{stage_index}]"
            cls._require_fields(stage, stage_path, ("code", "name"))
            gates = stage.get("gates", [])
            if not isinstance(gates, list):
                raise SdlcError(
                    ErrorCode.INVALID_ARGUMENT, f"{stage_path}.gates debe ser una lista"
                )
            for gate_index, gate in enumerate(gates):
                cls._require_fields(gate, f"{stage_path}.gates[{gate_index}]", ("code", "name"))
        for exception_index, exception in enumerate(exceptions):
            cls._require_fields(
                exception, f"exceptions[{exception_index}]", ("gate_code", "code", "reason")
            )

    @staticmethod
    def _require_fields(data: Any, path: str, fields: tuple[str, ...]) -> None:
        if not isinstance(data, dict):
            raise SdlcError(ErrorCode.INVALID_ARGUMENT, f"{path} debe ser un objeto")
        for field in fields:
            value = data.get(field)
            if value is None or (isinstance(value, str) and not value.strip()):
                raise SdlcError(
                    ErrorCode.INVALID_ARGUMENT, f"Falta el campo obligatorio {path}.{field}"
                )

    @staticmethod
    def _parse_datetime(value: Any) -> datetime | None:
        if value is None:
            return None
        if not isinstance(value, str):
            raise SdlcError(ErrorCode.INVALID_ARGUMENT, _INVALID_VALIDITY)
        try:
            return datetime.fromisoformat(value)
        except ValueError as error:
            raise SdlcError(ErrorCode.INVALID_ARGUMENT, _INVALID_VALIDITY) from error
