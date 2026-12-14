"""Traduccion de errores de validacion de argumentos a JSON (SPEC-016, D-10).

Se ejercita en proceso con el cliente MCP directo para que la cobertura registre estas
rutas; las pruebas por stdio real siguen en tests/integration/test_mcp_protocol.py.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, cast
from uuid import uuid4

import pytest
from mcp import Client
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import CallToolResult
from pydantic import BaseModel, ValidationError

from sdlc_manager.config import Settings
from sdlc_manager.domain.errors import ErrorCode
from sdlc_manager.mcp.errors import (
    StructuredErrorMCPServer,
    _field_path,
    _reason,
    validation_error_message,
)
from sdlc_manager.mcp.server import get_server_for_tests

ROOT = Path(__file__).parents[2]
PROJECT_ID = "00e57f27-4f4c-47d0-be96-84f1b7162a99"


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        database_url=f"sqlite:///{tmp_path / 'errors.db'}",
        policy_paths=[str(ROOT / "knowledge" / "rules")],
        project_root=ROOT,
    )


def _payload(result: Any) -> dict[str, Any]:
    assert isinstance(result, CallToolResult)
    assert result.is_error is True
    payload = json.loads(cast(Any, result.content[0]).text)
    assert result.structured_content == payload
    return cast(dict[str, Any], payload)


def _validation_error(model: type[BaseModel], data: dict[str, Any]) -> ValidationError:
    with pytest.raises(ValidationError) as raised:
        model.model_validate(data)
    return raised.value


def test_field_path_formats_nested_fields_indexes_and_empty_location() -> None:
    assert _field_path(()) == "argumentos"
    assert _field_path(("input",)) == "input"
    assert _field_path(("input", "stages", 0, "gates", 2, "name")) == (
        "input.stages[0].gates[2].name"
    )
    assert _field_path((0, "code")) == "[0].code"


def test_reason_maps_custom_value_errors_and_limits() -> None:
    cases: list[tuple[dict[str, Any], str]] = [
        (
            {"type": "value_error", "ctx": {"error": ValueError("UUID must be valid")}},
            "debe ser un UUID valido",
        ),
        (
            {
                "type": "value_error",
                "ctx": {"error": ValueError("timestamp debe incluir zona horaria UTC")},
            },
            "timestamp debe incluir zona horaria UTC",
        ),
        ({"type": "value_error", "ctx": {}}, "valor invalido"),
        (
            {"type": "string_too_short", "ctx": {"min_length": 3}},
            "debe tener al menos 3 caracteres",
        ),
        ({"type": "too_long", "ctx": {}}, "valor invalido"),
        ({"type": "int_type"}, "debe ser un entero"),
        ({"type": "dict_type"}, "debe ser un objeto"),
        ({"type": "unknown_kind"}, "valor invalido"),
    ]
    for error, expected in cases:
        details = cast(Any, {"loc": ("input",), "msg": "x", **error})
        assert _reason(details) == expected


def test_validation_message_limits_reported_errors_to_five() -> None:
    class Many(BaseModel):
        a: int
        b: int
        c: int
        d: int
        e: int
        f: int
        g: int

    message = validation_error_message(_validation_error(Many, {}))
    assert message.startswith("Argumentos invalidos: a: campo obligatorio")
    assert message.count("campo obligatorio") == 5
    assert message.endswith("y 2 error(es) mas")


async def _call(server: StructuredErrorMCPServer, name: str, arguments: dict[str, Any]) -> Any:
    return await server.call_tool(name, arguments)


@pytest.mark.asyncio
async def test_argument_validation_errors_become_invalid_argument_json(tmp_path: Path) -> None:
    server, _ = get_server_for_tests(_settings(tmp_path))
    assert isinstance(server, StructuredErrorMCPServer)
    event_base = {
        "event_id": str(uuid4()),
        "event_type": "file_changed",
        "source_client": "test",
        "timestamp": "2026-12-14T00:00:00Z",
    }
    cases: list[tuple[str, dict[str, Any], str]] = [
        (
            "create_sprint",
            {"input": {"project_id": "abc", "name": "Sprint"}},
            "input.project_id: debe ser un UUID valido",
        ),
        ("create_sprint", {"input": {"project_id": PROJECT_ID}}, "input.name: campo obligatorio"),
        (
            "create_sprint",
            {"input": {"project_id": PROJECT_ID, "name": ""}},
            "input.name: debe tener al menos 1 caracteres",
        ),
        (
            "create_sprint",
            {"input": {"project_id": PROJECT_ID, "name": "x" * 201}},
            "input.name: debe tener como maximo 200 caracteres",
        ),
        (
            "create_user_story",
            {"input": {"project_id": PROJECT_ID, "title": "HU", "acceptance_criteria": "uno"}},
            "input.acceptance_criteria: debe ser una lista",
        ),
        (
            "create_user_story",
            {
                "input": {
                    "project_id": PROJECT_ID,
                    "title": "HU",
                    "dependencies": ["SECRET-DEP"],
                }
            },
            "input.dependencies[0]: debe ser un objeto",
        ),
        (
            "review_practice",
            {"input": {"practice_id": PROJECT_ID, "status": "SECRET-STATUS", "reviewed_by": "a"}},
            "input.status: formato no permitido",
        ),
        (
            "customize_sdlc_workflow",
            {"input": {"project_id": PROJECT_ID, "name": "W", "version": "2", "stages": []}},
            "input.stages: debe tener al menos 1 elementos",
        ),
        (
            "process_sdlc_event",
            {"input": {**event_base, "timestamp": "ayer"}},
            "input.timestamp: timestamp debe ser una fecha ISO valida",
        ),
        (
            "process_sdlc_event",
            {"input": {**event_base, "source_client": "bad client!"}},
            "input.source_client: formato no permitido",
        ),
        (
            "process_sdlc_event",
            {"input": {**event_base, "affected_files": ["f"] * 101}},
            "input.affected_files: debe tener como maximo 100 elementos",
        ),
    ]
    for tool, arguments, expected in cases:
        payload = _payload(await _call(server, tool, arguments))
        assert payload == {
            "error_code": "INVALID_ARGUMENT",
            "message": f"Argumentos invalidos: {expected}",
            "retryable": False,
        }, tool
        assert "SECRET" not in payload["message"]


@pytest.mark.asyncio
async def test_many_argument_errors_are_summarized(tmp_path: Path) -> None:
    server, _ = get_server_for_tests(_settings(tmp_path))
    payload = _payload(
        await _call(
            server,
            "register_experience",
            {"input": {"title": 1, "context": 2, "problem": 3, "root_cause": 4}},
        )
    )
    assert payload["error_code"] == "INVALID_ARGUMENT"
    assert "error(es) mas" in payload["message"]


@pytest.mark.asyncio
async def test_unknown_tool_is_not_reported_as_invalid_argument(tmp_path: Path) -> None:
    server, _ = get_server_for_tests(_settings(tmp_path))
    with pytest.raises(ToolError) as raised:
        await _call(server, "no_such_tool", {})
    assert "Unknown tool" in str(raised.value)
    assert not isinstance(raised.value.__cause__, ValidationError)


@pytest.mark.asyncio
async def test_valid_arguments_return_success_unchanged(tmp_path: Path) -> None:
    server, _ = get_server_for_tests(_settings(tmp_path))
    async with Client(server) as client:
        result = await client.call_tool("health_check", {})
    assert result.is_error is False
    assert result.structured_content is not None
    assert result.structured_content["status"] == "ok"
    assert ErrorCode.INVALID_ARGUMENT.value == "INVALID_ARGUMENT"
