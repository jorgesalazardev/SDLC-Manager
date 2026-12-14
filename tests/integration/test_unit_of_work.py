from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa
from mcp import Client

from sdlc_manager.application.event_schemas import SdlcEvent
from sdlc_manager.config import Settings
from sdlc_manager.domain.models import Project
from sdlc_manager.infrastructure.container import ApplicationContainer, build_container
from sdlc_manager.infrastructure.database.db import (
    SqlAlchemyUnitOfWork,
    create_database_engine,
    create_schema,
    create_session_factory,
)
from sdlc_manager.infrastructure.repositories.sqlalchemy_repositories import (
    SqlAlchemyProjectRepository,
)
from sdlc_manager.infrastructure.workflow.loader import WorkflowInitializer, load_workflow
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

    with pytest.raises(RuntimeError), unit_of_work.transaction():
        projects.save(first)
        projects.save(second)
        raise RuntimeError("boom")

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
    with pytest.raises(RuntimeError):
        container.workflow_service.customize(
            project.id, "Custom", "2.0.0", _stages({"code": "lint", "name": "Lint"})
        )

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
    with pytest.raises(RuntimeError):
        container.event_processor.process(
            make_event("task_completed", project_id=project.id, user_story_id=story.id)
        )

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
