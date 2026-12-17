from __future__ import annotations

import json
import logging
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from mcp import Client
from mcp.client.stdio import StdioServerParameters

from sdlc_manager.config import Settings
from sdlc_manager.domain.enums import KnowledgeScope, ReviewStatus
from sdlc_manager.domain.models import Project
from sdlc_manager.infrastructure.container import build_container
from sdlc_manager.infrastructure.database.migrations import run_migrations
from sdlc_manager.mcp.server import get_server_for_tests

PROJECT_ID = "00e57f27-4f4c-47d0-be96-84f1b7162a99"


def assert_invalid_argument(result, expected_detail: str) -> None:
    """D-10: el error llega como isError con JSON {error_code, message, retryable}."""
    assert result.is_error is True
    payload = json.loads(result.content[0].text)
    assert payload["error_code"] == "INVALID_ARGUMENT"
    assert payload["retryable"] is False
    assert expected_detail in payload["message"]
    assert result.structured_content == payload
    assert "pydantic.dev" not in result.content[0].text
    assert "Error executing tool" not in result.content[0].text
    assert "Traceback" not in result.content[0].text


def resolve_json_schema(schema: dict, root: dict) -> dict:
    resolved = schema
    while "$ref" in resolved:
        reference = resolved["$ref"]
        definition_name = reference.rsplit("/", maxsplit=1)[-1]
        resolved = root["$defs"][definition_name]
    return resolved


@pytest.mark.asyncio
async def test_mcp_discovers_and_invokes_tools(tmp_path: Path) -> None:
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'mcp.db'}",
        policy_paths=[str(Path(__file__).parents[2] / "knowledge" / "rules")],
        project_root=Path(__file__).parents[2],
    )
    server, _ = get_server_for_tests(settings)
    async with Client(server) as client:
        tools = await client.list_tools()
        names = {tool.name for tool in tools.tools}
        assert {
            "health_check",
            "evaluate_gate",
            "register_evidence",
            "get_sdlc_workflow",
            "register_practice",
        }.issubset(names)
        result = await client.call_tool("health_check", {})
        assert result.is_error is False
        assert result.structured_content["status"] == "ok"
        project_result = await client.call_tool(
            "create_project", {"input": {"name": "MCP workflow project"}}
        )
        workflow_result = await client.call_tool(
            "get_sdlc_workflow",
            {"input": {"project_id": project_result.structured_content["id"]}},
        )
        assert workflow_result.is_error is False
        assert len(workflow_result.structured_content["stages"]) == 9


@pytest.mark.asyncio
async def test_mcp_stdio_transport_discovers_tools(tmp_path: Path) -> None:
    root = Path(__file__).parents[2]
    parameters = StdioServerParameters(
        command=str(root / ".venv" / "bin" / "python"),
        args=["-m", "sdlc_manager"],
        env={
            "SDLC_MANAGER_DATABASE_URL": f"sqlite:///{tmp_path / 'stdio.db'}",
            "SDLC_MANAGER_POLICY_PATHS": json.dumps([str(root / "knowledge" / "rules")]),
            "SDLC_MANAGER_PROJECT_ROOT": str(root),
            "SDLC_MANAGER_AUTO_MIGRATE": "true",
        },
    )
    async with Client(parameters) as client:
        tools = await client.list_tools()
        assert "evaluate_gate" in {tool.name for tool in tools.tools}


@pytest.mark.asyncio
async def test_mcp_stdio_accepts_json_uuid_and_detects_generic_policy(
    tmp_path: Path,
) -> None:
    root = Path(__file__).parents[2]
    database_url = f"sqlite:///{tmp_path / 'uuid.db'}"
    settings = Settings(
        database_url=database_url,
        policy_paths=[str(root / "knowledge" / "rules")],
        project_root=root,
    )
    run_migrations(settings)
    container = build_container(settings, initialize_schema=False)
    container.service.projects.save(Project(id=UUID(PROJECT_ID), name="MCP UUID test"))

    parameters = StdioServerParameters(
        command=str(root / ".venv" / "bin" / "python"),
        args=["-m", "sdlc_manager"],
        env={
            "SDLC_MANAGER_DATABASE_URL": database_url,
            "SDLC_MANAGER_POLICY_PATHS": json.dumps([str(root / "knowledge" / "rules")]),
            "SDLC_MANAGER_PROJECT_ROOT": str(root),
            "SDLC_MANAGER_AUTO_MIGRATE": "true",
        },
    )

    async with Client(parameters) as client:
        tools = await client.list_tools()
        applicable_rules = next(tool for tool in tools.tools if tool.name == "get_applicable_rules")
        schema = applicable_rules.input_schema
        input_schema = resolve_json_schema(schema["properties"]["input"], schema)
        project_schema = resolve_json_schema(input_schema["properties"]["project_id"], schema)
        assert project_schema["type"] == "string"
        assert project_schema["format"] == "uuid"
        event_tool = next(tool for tool in tools.tools if tool.name == "process_sdlc_event")
        event_input = resolve_json_schema(
            event_tool.input_schema["properties"]["input"], event_tool.input_schema
        )
        event_id_schema = resolve_json_schema(
            event_input["properties"]["event_id"], event_tool.input_schema
        )
        assert event_id_schema["type"] == "string"
        assert event_id_schema["format"] == "uuid"

        valid_result = await client.call_tool(
            "get_applicable_rules",
            {
                "input": {
                    "project_id": PROJECT_ID,
                    "event": "file_change",
                    "stage": "implementation",
                    "changed_files": ["artifacts/sample.artifact"],
                    "context": {},
                }
            },
        )
        assert valid_result.is_error is False
        assert "DEMO-001" in {rule["id"] for rule in valid_result.structured_content["rules"]}

        event_id = str(uuid4())
        event_result = await client.call_tool(
            "process_sdlc_event",
            {
                "input": {
                    "event_id": event_id,
                    "event_type": "session_started",
                    "source_client": "mcp-inspector",
                    "timestamp": "2026-11-15T00:00:00Z",
                    "context": {},
                }
            },
        )
        duplicate_event_result = await client.call_tool(
            "process_sdlc_event",
            {
                "input": {
                    "event_id": event_id,
                    "event_type": "session_started",
                    "source_client": "mcp-inspector",
                    "timestamp": "2026-11-15T00:00:00Z",
                    "context": {},
                }
            },
        )
        assert event_result.is_error is False
        assert event_result.structured_content["status"] == "PROCESSED"
        assert duplicate_event_result.structured_content["status"] == "DUPLICATE"

        for invalid_project_id in ("", "not-a-uuid"):
            invalid_result = await client.call_tool(
                "get_applicable_rules",
                {
                    "input": {
                        "project_id": invalid_project_id,
                        "event": "file_change",
                        "stage": "implementation",
                        "changed_files": [],
                        "context": {},
                    }
                },
            )
            assert invalid_result.is_error is True
            assert_invalid_argument(invalid_result, "input.project_id: debe ser un UUID valido")


@pytest.mark.asyncio
async def test_mcp_practices_normalize_file_changed_event(tmp_path: Path) -> None:
    root = Path(__file__).parents[2]
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'practices.db'}",
        policy_paths=[str(root / "knowledge" / "rules")],
        project_root=root,
    )
    run_migrations(settings)
    container = build_container(settings, initialize_schema=False)
    project = container.service.create_project("MCP practice project")
    practice = container.service.register_practice(
        title="Validar campos de texto",
        context="Cambios HTML",
        triggers={"event": "file_change", "file_extensions": [".html"]},
        intervention_message="Prevenir SQL injection",
        severity="HIGH",
        scope=KnowledgeScope.PROJECT,
        project_id=project.id,
    )
    container.service.review_practice(practice.id, ReviewStatus.APPROVED, "reviewer")
    server, _ = get_server_for_tests(settings)

    async with Client(server) as client:
        result = await client.call_tool(
            "get_applicable_practices",
            {
                "input": {
                    "event": "file_changed",
                    "stage": "implementation",
                    "changed_files": ["index.html"],
                    "project_id": str(project.id),
                }
            },
        )

    assert result.is_error is False
    assert [item["id"] for item in result.structured_content["practices"]] == [str(practice.id)]


def _settings(tmp_path: Path, name: str) -> Settings:
    root = Path(__file__).parents[2]
    return Settings(
        database_url=f"sqlite:///{tmp_path / name}",
        policy_paths=[str(root / "knowledge" / "rules")],
        project_root=root,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("event", ["file_changed", "file_change"])
async def test_mcp_rules_are_returned_for_canonical_and_alias_event(
    tmp_path: Path, event: str
) -> None:
    server, container = get_server_for_tests(_settings(tmp_path, "events.db"))
    project = container.service.create_project("Evento canonico")
    async with Client(server) as client:
        result = await client.call_tool(
            "get_applicable_rules",
            {
                "input": {
                    "project_id": str(project.id),
                    "event": event,
                    "stage": "implementation",
                    "changed_files": ["artifacts/sample.artifact"],
                    "context": {},
                }
            },
        )
    assert result.is_error is False
    assert [rule["id"] for rule in result.structured_content["rules"]] == ["DEMO-001"]


@pytest.mark.asyncio
async def test_mcp_domain_error_is_structured_and_stable(tmp_path: Path) -> None:
    server, _ = get_server_for_tests(_settings(tmp_path, "errors.db"))
    missing = str(uuid4())
    async with Client(server) as client:
        result = await client.call_tool("get_sdlc_workflow", {"input": {"project_id": missing}})
    assert result.is_error is True
    expected = {
        "error_code": "PROJECT_NOT_FOUND",
        "message": "Proyecto no encontrado",
        "retryable": False,
    }
    assert result.structured_content == expected
    assert json.loads(result.content[0].text) == expected
    assert missing not in result.content[0].text


@pytest.mark.asyncio
async def test_mcp_story_error_does_not_echo_identifiers(tmp_path: Path) -> None:
    server, container = get_server_for_tests(_settings(tmp_path, "story.db"))
    project = container.service.create_project("Historia ausente")
    async with Client(server) as client:
        result = await client.call_tool(
            "analyze_user_story",
            {"input": {"project_id": str(project.id), "user_story_id": str(uuid4())}},
        )
    assert result.is_error is True
    assert result.structured_content["error_code"] == "STORY_NOT_FOUND"


@pytest.mark.asyncio
async def test_mcp_unexpected_error_is_generic_and_logged_without_leaking(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    server, container = get_server_for_tests(_settings(tmp_path, "boom.db"))

    def explode() -> list[dict]:
        raise RuntimeError("secreto en /home/usuario/datos.db")

    monkeypatch.setattr(container.service, "list_policies", lambda *_: explode())
    async with Client(server) as client:
        result = await client.call_tool("list_policies", {"input": {}})
    assert result.is_error is True
    assert result.structured_content == {
        "error_code": "INTERNAL_ERROR",
        "message": "Error interno del servidor",
        "retryable": False,
    }
    assert "secreto" not in result.content[0].text
    assert "Traceback" not in result.content[0].text
    assert "secreto" in caplog.text


@pytest.mark.asyncio
async def test_mcp_successful_tool_is_unaffected_by_error_wrapper(tmp_path: Path) -> None:
    server, _ = get_server_for_tests(_settings(tmp_path, "ok.db"))
    async with Client(server) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
        result = await client.call_tool("health_check", {})
    assert tools["get_sdlc_workflow"].input_schema["properties"]["input"]
    assert tools["health_check"].output_schema is not None
    assert result.is_error is False


@pytest.mark.asyncio
async def test_mcp_stdio_returns_structured_domain_error(tmp_path: Path) -> None:
    root = Path(__file__).parents[2]
    parameters = StdioServerParameters(
        command=str(root / ".venv" / "bin" / "python"),
        args=["-m", "sdlc_manager"],
        env={
            "SDLC_MANAGER_DATABASE_URL": f"sqlite:///{tmp_path / 'stdio-error.db'}",
            "SDLC_MANAGER_POLICY_PATHS": json.dumps([str(root / "knowledge" / "rules")]),
            "SDLC_MANAGER_PROJECT_ROOT": str(root),
            "SDLC_MANAGER_AUTO_MIGRATE": "true",
        },
    )
    async with Client(parameters) as client:
        result = await client.call_tool("get_sdlc_workflow", {"input": {"project_id": PROJECT_ID}})
    assert result.is_error is True
    assert result.structured_content["error_code"] == "PROJECT_NOT_FOUND"


def test_migrations_do_not_disable_existing_loggers(tmp_path: Path) -> None:
    root = Path(__file__).parents[2]
    logger = logging.getLogger("sdlc_manager.mcp.errors")
    run_migrations(
        Settings(
            database_url=f"sqlite:///{tmp_path / 'loggers.db'}",
            policy_paths=[],
            project_root=root,
        )
    )
    assert logger.disabled is False


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("stages", "exceptions", "location"),
    [
        (
            [{"code": "build", "name": "Build", "gates": [{"code": "lint"}]}],
            [],
            "stages[0].gates[0].name",
        ),
        ([{"name": "Build"}], [], "stages[0].code"),
        (
            [{"code": "build", "name": "Build"}],
            [{"gate_code": "lint", "code": "EXC-1"}],
            "exceptions[0].reason",
        ),
        ([{"code": "build", "name": "Build", "gates": ["SECRET-VALUE"]}], [], "stages[0].gates[0]"),
    ],
)
async def test_mcp_customize_rejects_incomplete_data_before_writing(
    tmp_path: Path, stages: list, exceptions: list, location: str
) -> None:
    server, container = get_server_for_tests(_settings(tmp_path, "customize-invalid.db"))
    project = container.service.create_project("Customize invalid")
    async with Client(server) as client:
        result = await client.call_tool(
            "customize_sdlc_workflow",
            {
                "input": {
                    "project_id": str(project.id),
                    "name": "Custom",
                    "version": "2.0.0",
                    "stages": stages,
                    "exceptions": exceptions,
                }
            },
        )
    assert result.is_error is True
    assert result.structured_content["error_code"] == "INVALID_ARGUMENT"
    assert location in result.structured_content["message"]
    assert "SECRET-VALUE" not in result.content[0].text
    assert str(project.id) not in result.content[0].text


def _stdio_parameters(tmp_path: Path, name: str) -> StdioServerParameters:
    root = Path(__file__).parents[2]
    return StdioServerParameters(
        command=str(root / ".venv" / "bin" / "python"),
        args=["-m", "sdlc_manager"],
        env={
            "SDLC_MANAGER_DATABASE_URL": f"sqlite:///{tmp_path / name}",
            "SDLC_MANAGER_POLICY_PATHS": json.dumps([str(root / "knowledge" / "rules")]),
            "SDLC_MANAGER_PROJECT_ROOT": str(root),
            "SDLC_MANAGER_AUTO_MIGRATE": "true",
        },
    )


@pytest.mark.asyncio
async def test_mcp_stdio_argument_validation_errors_are_structured_json(tmp_path: Path) -> None:
    """Hallazgo de la validacion manual en Kiro Crew (SPEC-016, tarea 9).

    El SDK valida los argumentos antes de invocar la herramienta, asi que `tool_errors`
    no ve estos errores. Deben llegar igual como JSON con INVALID_ARGUMENT.
    """
    async with Client(_stdio_parameters(tmp_path, "stdio-validation.db")) as client:
        tools = (await client.list_tools()).tools
        assert len(tools) == 22
        sprint_tool = next(tool for tool in tools if tool.name == "create_sprint")
        sprint_input = resolve_json_schema(
            sprint_tool.input_schema["properties"]["input"], sprint_tool.input_schema
        )
        assert {"project_id", "name"}.issubset(sprint_input["properties"])
        assert set(sprint_input["required"]) == {"project_id", "name"}

        cases = [
            # UUID invalido (paso 10 de la prueba en Kiro Crew).
            (
                "create_sprint",
                {"input": {"project_id": "abc", "name": "Sprint 1"}},
                "input.project_id: debe ser un UUID valido",
            ),
            # Campo requerido faltante.
            (
                "create_sprint",
                {"input": {"project_id": PROJECT_ID}},
                "input.name: campo obligatorio",
            ),
            # Objeto `input` ausente.
            ("create_project", {}, "input: campo obligatorio"),
            # Tipo erroneo.
            (
                "create_user_story",
                {
                    "input": {
                        "project_id": PROJECT_ID,
                        "title": "Historia",
                        "acceptance_criteria": "un criterio",
                    }
                },
                "input.acceptance_criteria: debe ser una lista",
            ),
            (
                "create_sprint",
                {"input": {"project_id": PROJECT_ID, "name": 42}},
                "input.name: debe ser texto",
            ),
            # Varios errores a la vez.
            (
                "process_sdlc_event",
                {"input": {"event_id": "x"}},
                "input.event_type: campo obligatorio",
            ),
        ]
        for tool_name, arguments, expected_detail in cases:
            result = await client.call_tool(tool_name, arguments)
            assert_invalid_argument(result, expected_detail)
            assert "abc" not in result.content[0].text
            assert "un criterio" not in result.content[0].text

        # Una herramienta inexistente no es un error de argumentos: sigue igual que antes.
        unknown = await client.call_tool("no_such_tool", {})
        assert unknown.is_error is True
