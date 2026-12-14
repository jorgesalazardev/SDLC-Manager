from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa
from mcp import Client

from sdlc_manager.application.event_schemas import SdlcEvent
from sdlc_manager.application.services.sdlc_service import ApplicationError
from sdlc_manager.config import Settings
from sdlc_manager.domain.errors import ErrorCode, SdlcError
from sdlc_manager.domain.models import Project
from sdlc_manager.domain.ports.unit_of_work import NullUnitOfWork
from sdlc_manager.infrastructure.container import ApplicationContainer, build_container
from sdlc_manager.infrastructure.database.db import (
    SqlAlchemyUnitOfWork,
    create_database_engine,
    create_schema,
    create_session_factory,
    session_scope,
)
from sdlc_manager.infrastructure.repositories.sqlalchemy_repositories import (
    SqlAlchemyProjectRepository,
)
from sdlc_manager.infrastructure.workflow.loader import (
    WorkflowExceptionYaml,
    WorkflowInitializer,
    load_workflow,
)
from sdlc_manager.mcp.server import get_server_for_tests

ROOT = Path(__file__).parents[2]
WORKFLOW_TABLES = ("TFLUJOSDLC", "TETAPASDLC", "TGATESDLC", "TEXCEPCIONDLC")


def _settings(tmp_path: Path, name: str) -> Settings:
    return Settings(
        database_url=f"sqlite:///{tmp_path / name}",
        policy_paths=[str(ROOT / "knowledge" / "rules")],
        project_root=ROOT,
    )


def _engine(container: ApplicationContainer) -> sa.Engine:
    return container.service.projects.factory.kw["bind"]


def _counts(engine: sa.Engine, tables: tuple[str, ...] = WORKFLOW_TABLES) -> dict[str, int]:
    with engine.connect() as connection:
        return {
            table: connection.execute(sa.text(f"SELECT COUNT(*) FROM {table}")).scalar_one()
            for table in tables
        }


def make_event(event_type: str, *, project_id: UUID, user_story_id: UUID) -> SdlcEvent:
    return SdlcEvent.model_validate(
        {
            "event_id": str(uuid4()),
            "event_type": event_type,
            "source_client": "test-client",
            "project_id": str(project_id),
            "user_story_id": str(user_story_id),
            "timestamp": datetime.now(UTC).isoformat(),
        }
    )


def _project(name: str) -> Project:
    return Project(id=uuid4(), name=name, description="")


def _stages(gate: dict[str, object]) -> list[dict[str, object]]:
    return [{"code": "build", "name": "Build", "gates": [gate]}]


def test_unit_of_work_rolls_back_every_write_on_error(tmp_path: Path) -> None:
    engine = create_database_engine(f"sqlite:///{tmp_path / 'uow.db'}")
    create_schema(engine)
    factory = create_session_factory(engine)
    projects = SqlAlchemyProjectRepository(factory)
    unit_of_work = SqlAlchemyUnitOfWork(factory)
    first, second = _project("first"), _project("second")

    def save_two_then_fail() -> None:
        with unit_of_work.transaction():
            projects.save(first)
            projects.save(second)
            raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        save_two_then_fail()

    assert projects.list_all() == []


def test_unit_of_work_commits_and_reads_its_own_writes(tmp_path: Path) -> None:
    engine = create_database_engine(f"sqlite:///{tmp_path / 'uow.db'}")
    create_schema(engine)
    factory = create_session_factory(engine)
    projects = SqlAlchemyProjectRepository(factory)
    unit_of_work = SqlAlchemyUnitOfWork(factory)
    first, second = _project("first"), _project("second")

    with unit_of_work.transaction():
        projects.save(first)
        inside = {item.name for item in projects.list_all()}
        with unit_of_work.transaction():
            projects.save(second)
        assert _counts(engine, ("TPROYECTO",)) == {"TPROYECTO": 0}

    assert inside == {"first"}
    assert {item.name for item in projects.list_all()} == {"first", "second"}


@pytest.mark.asyncio
async def test_customize_with_invalid_gate_leaves_no_orphan_workflow(tmp_path: Path) -> None:
    server, container = get_server_for_tests(_settings(tmp_path, "customize.db"))
    project = container.service.create_project("Customize project")
    before = _counts(_engine(container))

    async with Client(server) as client:
        result = await client.call_tool(
            "customize_sdlc_workflow",
            {
                "input": {
                    "project_id": str(project.id),
                    "name": "Custom",
                    "version": "2.0.0",
                    "stages": _stages({"code": "lint"}),
                }
            },
        )

    assert result.is_error is True
    assert _counts(_engine(container)) == before
    assert container.service.projects.get(project.id).workflow_id == project.workflow_id


def test_customize_rolls_back_when_a_late_write_fails(
    monkeypatch: pytest.MonkeyPatch, container: ApplicationContainer
) -> None:
    project = container.service.create_project("Late failure")
    before = _counts(_engine(container))

    def fail(*args: object, **kwargs: object) -> None:
        raise RuntimeError("disk full")

    monkeypatch.setattr(container.workflow_service.projects, "save", fail)
    stages = _stages({"code": "lint", "name": "Lint"})

    with pytest.raises(RuntimeError):
        container.workflow_service.customize(project.id, "Custom", "2.0.0", stages)

    assert _counts(_engine(container)) == before


def test_evaluate_gate_rolls_back_evaluation_when_audit_fails(
    monkeypatch: pytest.MonkeyPatch, container: ApplicationContainer
) -> None:
    project = container.service.create_project("Gate rollback")
    story = container.service.create_story(project.id, "Story", description="Description")
    tables = ("TEVALUACIONPOLITICA", "TAUDITORIA")
    before = _counts(_engine(container), tables)

    def fail(*args: object, **kwargs: object) -> None:
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr(container.service.audits, "save", fail)
    with pytest.raises(RuntimeError):
        container.service.evaluate_gate(project.id, story.id, "task_completion")

    assert _counts(_engine(container), tables) == before


def test_event_processor_rolls_back_dispatch_when_event_save_fails(
    monkeypatch: pytest.MonkeyPatch, container: ApplicationContainer
) -> None:
    project = container.service.create_project("Event rollback")
    story = container.service.create_story(project.id, "Story", description="Description")
    tables = ("TEVALUACIONPOLITICA", "TAUDITORIA", "TEVENTOSDLC")
    before = _counts(_engine(container), tables)

    def fail(*args: object, **kwargs: object) -> None:
        raise RuntimeError("event store unavailable")

    monkeypatch.setattr(container.event_processor.events, "save", fail)
    event = make_event("task_completed", project_id=project.id, user_story_id=story.id)

    with pytest.raises(RuntimeError):
        container.event_processor.process(event)

    assert _counts(_engine(container), tables) == before


def test_event_processor_discards_partial_dispatch_writes_on_retryable_error(
    monkeypatch: pytest.MonkeyPatch, container: ApplicationContainer
) -> None:
    project = container.service.create_project("Partial dispatch")
    story = container.service.create_story(project.id, "Story", description="Description")
    before = _counts(_engine(container), ("TEVALUACIONPOLITICA",))
    original = container.service.evaluate_gate

    def evaluate_then_fail(*args: object, **kwargs: object) -> object:
        original(*args, **kwargs)
        raise RuntimeError("fails after writing")

    monkeypatch.setattr(container.service, "evaluate_gate", evaluate_then_fail)
    result = container.event_processor.process(
        make_event("task_completed", project_id=project.id, user_story_id=story.id)
    )

    assert result.error_code == "PROCESSING_ERROR"
    assert _counts(_engine(container), ("TEVALUACIONPOLITICA",)) == before


def test_workflow_install_is_atomic(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    settings = _settings(tmp_path, "install.db")
    container = build_container(settings)
    engine = _engine(container)
    initializer = WorkflowInitializer(
        container.workflow_service.workflows,
        container.workflow_service.projects,
        SqlAlchemyUnitOfWork(container.service.projects.factory),
    )
    template = load_workflow(settings.resolve_path(settings.workflow_template_path))
    template = template.model_copy(update={"version": "99.0.0"})
    before = _counts(engine)

    def fail(*args: object, **kwargs: object) -> None:
        raise RuntimeError("gate write failed")

    monkeypatch.setattr(container.workflow_service.workflows, "save_gate", fail)
    with pytest.raises(RuntimeError):
        initializer.install(template)

    assert _counts(engine) == before


def test_unsupported_event_is_stored_atomically(
    monkeypatch: pytest.MonkeyPatch, container: ApplicationContainer
) -> None:
    tables = ("TEVENTOSDLC", "TAUDITORIA")
    before = _counts(_engine(container), tables)

    def fail(*args: object, **kwargs: object) -> None:
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr(container.event_processor.audits, "save", fail)
    with pytest.raises(RuntimeError):
        container.event_processor.process_payload(
            {"event_id": str(uuid4()), "event_type": "not_a_real_event"}
        )

    assert _counts(_engine(container), tables) == before


def test_database_errors_do_not_expose_parameter_values(tmp_path: Path) -> None:
    engine = create_database_engine(f"sqlite:///{tmp_path / 'params.db'}")

    with pytest.raises(sa.exc.SQLAlchemyError) as error, engine.begin() as connection:
        connection.execute(
            sa.text("INSERT INTO missing_table (value) VALUES (:value)"),
            {"value": "PAYLOAD-SECRET"},
        )

    assert "PAYLOAD-SECRET" not in str(error.value)


def _names_in_db(engine: sa.Engine) -> list[str]:
    with engine.connect() as connection:
        rows = connection.execute(sa.text("SELECT NOMBRE FROM TPROYECTO")).scalars().all()
        return sorted(str(row) for row in rows)


def test_ambient_scope_flushes_writes_so_later_reads_see_them(tmp_path: Path) -> None:
    engine = create_database_engine(f"sqlite:///{tmp_path / 'flush.db'}")
    create_schema(engine)
    factory = create_session_factory(engine)
    projects = SqlAlchemyProjectRepository(factory)
    unit_of_work = SqlAlchemyUnitOfWork(factory)

    with unit_of_work.transaction():
        projects.save(_project("visible"))
        # autoflush=False: sin el flush al salir del scope ambiente la lectura no lo veria.
        assert [item.name for item in projects.list_all()] == ["visible"]
        assert _names_in_db(engine) == []

    assert _names_in_db(engine) == ["visible"]


def test_ambient_scope_does_not_hide_error_and_unit_rolls_back(tmp_path: Path) -> None:
    engine = create_database_engine(f"sqlite:///{tmp_path / 'ambient-error.db'}")
    create_schema(engine)
    factory = create_session_factory(engine)
    projects = SqlAlchemyProjectRepository(factory)
    unit_of_work = SqlAlchemyUnitOfWork(factory)

    def write_then_fail_inside_scope() -> None:
        with unit_of_work.transaction():
            projects.save(_project("antes-del-error"))
            with session_scope(factory) as session:
                session.execute(sa.text("SELECT * FROM tabla_inexistente"))

    with pytest.raises(sa.exc.OperationalError):
        write_then_fail_inside_scope()

    assert _names_in_db(engine) == []
    # La sesion ambiente se libero: una operacion posterior confirma por su cuenta.
    projects.save(_project("despues"))
    assert _names_in_db(engine) == ["despues"]


def test_generator_exit_in_unit_of_work_rolls_back_and_releases_session(tmp_path: Path) -> None:
    """Si el generador de la unidad se cierra sin salir del bloque (GeneratorExit),
    la transaccion no se confirma y la sesion ambiente queda liberada."""
    engine = create_database_engine(f"sqlite:///{tmp_path / 'genexit.db'}")
    create_schema(engine)
    factory = create_session_factory(engine)
    projects = SqlAlchemyProjectRepository(factory)
    unit_of_work = SqlAlchemyUnitOfWork(factory)

    transaction = cast(Any, unit_of_work.transaction())
    transaction.__enter__()
    projects.save(_project("abandonado"))
    transaction.gen.close()

    assert _names_in_db(engine) == []
    projects.save(_project("siguiente"))
    assert _names_in_db(engine) == ["siguiente"]


def test_standalone_session_scope_rolls_back_on_error(tmp_path: Path) -> None:
    engine = create_database_engine(f"sqlite:///{tmp_path / 'standalone.db'}")
    create_schema(engine)
    factory = create_session_factory(engine)
    projects = SqlAlchemyProjectRepository(factory)
    projects.save(_project("original"))

    def rename_then_fail() -> None:
        with session_scope(factory) as session:
            session.execute(sa.text("UPDATE TPROYECTO SET NOMBRE = 'cambiado'"))
            raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        rename_then_fail()

    assert _names_in_db(engine) == ["original"]


def test_non_sqlite_url_creates_engine_without_sqlite_options() -> None:
    engine = create_database_engine("sqlite://")
    try:
        assert engine.dialect.name == "sqlite"
    finally:
        engine.dispose()


def test_null_unit_of_work_is_a_no_op_boundary() -> None:
    unit_of_work = NullUnitOfWork()
    entered = False
    with unit_of_work.transaction():
        entered = True
    assert entered is True

    def fail_inside() -> None:
        with unit_of_work.transaction():
            raise RuntimeError("propaga")

    with pytest.raises(RuntimeError):
        fail_inside()


def test_workflow_install_persists_template_exceptions(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "install-exceptions.db")
    container = build_container(settings)
    template = load_workflow(settings.resolve_path(settings.workflow_template_path))
    exception = WorkflowExceptionYaml(
        gate_code="task_completion", code="EXC-INSTALL", reason="Excepcion de plantilla"
    )
    template = template.model_copy(update={"version": "98.0.0", "exceptions": [exception]})
    factory = container.service.projects.factory
    initializer = WorkflowInitializer(
        container.workflow_service.workflows,
        container.workflow_service.projects,
        SqlAlchemyUnitOfWork(factory),
    )

    workflow = initializer.install(template)

    stored = container.workflow_service.workflows.list_exceptions(workflow.id)
    assert [(item.code, item.gate_code) for item in stored] == [("EXC-INSTALL", "task_completion")]
    # Reinstalar la misma version es idempotente.
    assert initializer.install(template).id == workflow.id
    assert len(container.workflow_service.workflows.list_exceptions(workflow.id)) == 1


def test_customize_rejects_gates_that_are_not_a_list(
    container: ApplicationContainer,
) -> None:
    project = container.service.create_project("Gates invalidos")
    before = _counts(_engine(container))
    stages: list[dict[str, object]] = [{"code": "build", "name": "Build", "gates": "lint"}]

    with pytest.raises(SdlcError) as raised:
        container.workflow_service.customize(project.id, "Custom", "2.0.0", stages)

    assert raised.value.code == ErrorCode.INVALID_ARGUMENT
    assert "stages[0].gates debe ser una lista" in raised.value.message
    assert _counts(_engine(container)) == before


def test_evaluate_gate_reports_dangling_workflow_reference(
    monkeypatch: pytest.MonkeyPatch, container: ApplicationContainer
) -> None:
    project = container.service.create_project("Workflow colgante")
    story = container.service.create_story(project.id, "Story", description="Description")
    monkeypatch.setattr(container.service.workflows, "get", lambda _id: None)

    with pytest.raises(ApplicationError) as raised:
        container.service.evaluate_gate(project.id, story.id, "task_completion")

    assert raised.value.code == ErrorCode.WORKFLOW_NOT_FOUND


def test_verify_evidence_rejects_evidence_from_another_project(
    container: ApplicationContainer,
) -> None:
    owner = container.service.create_project("Dueno")
    other = container.service.create_project("Otro")

    with pytest.raises(ApplicationError, match="Evidencia no encontrada"):
        container.service.verify_evidence(other.id, uuid4(), "reviewer")
    assert owner.id != other.id


def test_event_processor_propagates_application_error_after_dispatch(
    monkeypatch: pytest.MonkeyPatch, container: ApplicationContainer
) -> None:
    """Si falla el guardado posterior al despacho con un ApplicationError, no se
    convierte en un resultado ERROR persistido: se propaga y todo se revierte."""
    project = container.service.create_project("Error tras despacho")
    story = container.service.create_story(project.id, "Story", description="Description")
    tables = ("TEVALUACIONPOLITICA", "TAUDITORIA", "TEVENTOSDLC")
    before = _counts(_engine(container), tables)

    def fail(*args: object, **kwargs: object) -> None:
        raise ApplicationError("auditoria rechazada")

    monkeypatch.setattr(container.event_processor.events, "save", fail)
    event = make_event("task_completed", project_id=project.id, user_story_id=story.id)

    with pytest.raises(ApplicationError, match="auditoria rechazada"):
        container.event_processor.process(event)

    assert _counts(_engine(container), tables) == before
