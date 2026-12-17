"""SPEC-014: get_task_context por MCP en memoria y sdlc-manager context en proceso."""

from __future__ import annotations

import io
import json
from pathlib import Path
from uuid import uuid4

import pytest
from mcp import Client

from sdlc_manager import cli
from sdlc_manager.application.services.task_context_hook import HOOK_BUDGET
from sdlc_manager.cli import run_cli
from sdlc_manager.config import Settings, get_settings
from sdlc_manager.domain.errors import ErrorCode, SdlcError
from sdlc_manager.infrastructure.catalog.binding import bind_profile
from sdlc_manager.infrastructure.container import build_container
from sdlc_manager.mcp.server import get_server_for_tests

ROOT = Path(__file__).parents[2]
TOOL = "get_task_context"
PROFILE = "java-quarkus-gitlab"
RESOURCE_FILE = "src/main/java/FooResource.java"
DEMO = "builtin:catalog-demo"
DEVELOPMENT = "development"
ERROR_CODE = "error_code"
PHASE_FLAG = "--phase"
ROOT_FLAG = "--project-root"
CONTEXT = "context"
PROJECT_ID = "project_id"
INPUT = "input"
PHASE = "phase"


def prepare(tmp_path: Path) -> tuple[Settings, str]:
    root = tmp_path / "proyecto"
    root.mkdir()
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'mcp.db'}",
        policy_paths=[str(ROOT / "knowledge" / "rules")],
        catalog_paths=[DEMO],
        project_root=root,
    )
    # Igual que el arranque real: migraciones de Alembic, no create_schema.
    container = build_container(settings, initialize_schema=False, migrate=True)
    project = container.service.create_project("Demo")
    config = root / ".sdlc-manager" / "config.json"
    config.parent.mkdir()
    config.write_text(json.dumps({PROJECT_ID: str(project.id)}), encoding="utf-8")
    bind_profile(root, container.catalog, PROFILE)
    return settings, str(project.id)


@pytest.mark.asyncio
async def test_tool_returns_the_context(tmp_path: Path) -> None:
    settings, project_id = prepare(tmp_path)
    server, _ = get_server_for_tests(settings)
    async with Client(server) as client:
        result = await client.call_tool(
            TOOL, {INPUT: {PHASE: DEVELOPMENT, "files": [RESOURCE_FILE]}}
        )
    assert result.is_error is False
    payload = result.structured_content
    assert payload[PROJECT_ID] == project_id
    assert payload["profile"]["id"] == PROFILE
    assert [item["id"] for item in payload["steerings"]] == [
        "commit-messages",
        "quarkus-rest-conventions",
    ]
    assert str(tmp_path) not in json.dumps(payload)


@pytest.mark.asyncio
async def test_tool_errors_follow_d10(tmp_path: Path) -> None:
    settings, _ = prepare(tmp_path)
    server, _ = get_server_for_tests(settings)
    async with Client(server) as client:
        invalid = await client.call_tool(TOOL, {INPUT: {PHASE: "x", "files": ["/etc"]}})
        missing = await client.call_tool(
            TOOL, {INPUT: {PHASE: DEVELOPMENT, PROJECT_ID: str(uuid4())}}
        )
    assert invalid.is_error is True
    assert invalid.structured_content[ERROR_CODE] == ErrorCode.INVALID_ARGUMENT.value
    assert missing.structured_content == {
        ERROR_CODE: ErrorCode.PROJECT_NOT_FOUND.value,
        "message": "Proyecto no encontrado",
        "retryable": False,
    }


@pytest.fixture
def cli_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    settings, project_id = prepare(tmp_path)
    monkeypatch.setenv("SDLC_MANAGER_DATABASE_URL", settings.database_url)
    monkeypatch.setenv("SDLC_MANAGER_CATALOG_PATHS", json.dumps([DEMO]))
    get_settings.cache_clear()
    yield settings.project_root, project_id
    get_settings.cache_clear()


def run(argv: list[str]) -> tuple[int, str, str]:
    stdout = io.StringIO()
    stderr = io.StringIO()
    code = run_cli(argv, io.BytesIO(), stdout, stderr)
    return code, stdout.getvalue(), stderr.getvalue()


def test_cli_json_matches_the_tool_contract(cli_env) -> None:
    root, project_id = cli_env
    code, out, _ = run([CONTEXT, ROOT_FLAG, str(root), PHASE_FLAG, DEVELOPMENT])
    assert code == 0
    payload = json.loads(out)
    assert payload[PROJECT_ID] == project_id
    assert payload["profile"]["id"] == PROFILE


def test_cli_hook_stays_within_the_budget(cli_env) -> None:
    root, _ = cli_env
    argv = [CONTEXT, ROOT_FLAG, str(root), PHASE_FLAG, DEVELOPMENT, "--file", RESOURCE_FILE]
    code, out, _ = run([*argv, "--format", "hook", "--task", "revisar seguridad"])
    assert code == 0
    assert out.startswith("# Contexto SDLC: fase development")
    assert "### Convenciones REST con Quarkus" in out
    assert len(out) <= HOOK_BUDGET
    _, small, _ = run([*argv, "--format", "hook", "--max-chars", "500"])
    assert len(small) <= 500


def test_cli_errors_use_the_d10_json(cli_env) -> None:
    root, _ = cli_env
    code, out, _ = run([CONTEXT, ROOT_FLAG, str(root), PHASE_FLAG, "Mala"])
    assert code == 40
    assert json.loads(out)[ERROR_CODE] == ErrorCode.INVALID_ARGUMENT.value
    code, out, err = run(
        [CONTEXT, ROOT_FLAG, str(root), PHASE_FLAG, DEVELOPMENT, "--project-id", str(uuid4())]
    )
    assert code == 40
    assert json.loads(out)[ERROR_CODE] == ErrorCode.PROJECT_NOT_FOUND.value
    assert "contexto rechazado" in err


def test_cli_retryable_and_unexpected_errors(cli_env, monkeypatch: pytest.MonkeyPatch) -> None:
    root, _ = cli_env
    argv = [CONTEXT, ROOT_FLAG, str(root), PHASE_FLAG, DEVELOPMENT]

    def busy(*_: object, **__: object) -> None:
        raise SdlcError(ErrorCode.INTERNAL_ERROR, "Base ocupada", retryable=True)

    monkeypatch.setattr(cli, "build_container", busy)
    code, out, _ = run(argv)
    assert code == 51
    assert json.loads(out)["retryable"] is True

    def broken(*_: object, **__: object) -> None:
        raise RuntimeError(str(root))

    monkeypatch.setattr(cli, "build_container", broken)
    code, out, err = run(argv)
    assert code == 50
    assert json.loads(out)[ERROR_CODE] == ErrorCode.INTERNAL_ERROR.value
    assert str(root) not in out + err
