"""SPEC-013 Requirement 6: recursos y prompts del catalogo por MCP en memoria."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest
from mcp import Client
from mcp.shared.exceptions import MCPError

from sdlc_manager.cli import run_cli
from sdlc_manager.config import Settings
from sdlc_manager.infrastructure.catalog.loader import CatalogRealmMixedError
from sdlc_manager.mcp.server import create_server, get_server_for_tests

CATALOG_URI = "sdlc://catalog"
SKILLS = "skills"
CODE_REVIEW = "code-review"
STEERINGS = "steerings"
MISSING_ID = "no-existe"
ERROR_CODE = "error_code"
CATALOG = "catalog"
NOT_FOUND = "CATALOG_NOT_FOUND"
PROJECT_ROOT_FLAG = "--project-root"
PROFILE_FLAG = "--profile"
PYTHON_PROFILE = "python-uv-mcp"
ROOT = Path(__file__).parents[2]
DEMO = ROOT / "knowledge" / "catalog-demo"
ORG_MANIFEST = 'id: org\nkind: organization\norganization_id: acme\nversion: "1"\n'


def settings_for(tmp_path: Path, catalog_paths: list[str]) -> Settings:
    return Settings(
        database_url=f"sqlite:///{tmp_path / 'catalog.db'}",
        policy_paths=[str(ROOT / "knowledge" / "rules")],
        catalog_paths=catalog_paths,
        project_root=ROOT,
    )


@pytest.mark.asyncio
async def test_resources_list_and_read(tmp_path: Path) -> None:
    server, _ = get_server_for_tests(settings_for(tmp_path, ["builtin:catalog-demo"]))
    async with Client(server) as client:
        uris = {str(item.uri) for item in (await client.list_resources()).resources}
        assert {
            CATALOG_URI,
            "sdlc://profiles/java-quarkus-gitlab",
            "sdlc://profiles/python-uv-mcp",
            "sdlc://steerings/quarkus-rest-conventions",
            "sdlc://steerings/commit-messages",
            "sdlc://steerings/security-review",
        } <= uris
        assert "sdlc://steerings/experimental-idea" not in uris
        templates = {
            item.uri_template
            for item in (await client.list_resource_templates()).resource_templates
        }
        assert templates == {"sdlc://profiles/{id}", "sdlc://steerings/{id}"}

        index = json.loads((await client.read_resource(CATALOG_URI)).contents[0].text)
        assert index["realm"] == {"kind": "personal", "organization_id": None}
        assert index["catalogs"] == ["demo-personal"]
        assert [item["name"] for item in index[SKILLS]] == [CODE_REVIEW]
        assert "experimental-idea" not in {item["id"] for item in index[STEERINGS]}
        assert str(DEMO) not in json.dumps(index)

        profile = await client.read_resource("sdlc://profiles/java-quarkus-gitlab")
        assert profile.contents[0].mime_type == "application/json"
        assert json.loads(profile.contents[0].text)["build"] == "maven"
        steering = json.loads(
            (await client.read_resource("sdlc://steerings/quarkus-rest-conventions"))
            .contents[0]
            .text
        )
        assert steering["fileMatchPattern"] == ["**/*Resource.java"]
        assert steering["body"].startswith("- Devolver")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "uri",
    [
        "sdlc://steerings/experimental-idea",
        "sdlc://profiles/no-existe",
        "sdlc://profiles/..%2F..%2Fetc%2Fpasswd",
        "sdlc://steerings/%2Fetc%2Fpasswd",
        "sdlc://otra/cosa",
    ],
)
async def test_missing_draft_or_traversal_resources_fail_without_paths(
    tmp_path: Path, uri: str
) -> None:
    server, _ = get_server_for_tests(settings_for(tmp_path, [str(DEMO)]))
    async with Client(server) as client:
        with pytest.raises(MCPError) as raised:
            await client.read_resource(uri)
    message = raised.value.error.message
    assert str(DEMO) not in message
    assert str(ROOT) not in message
    assert "Traceback" not in message
    if uri.startswith("sdlc://steerings/experimental") or uri.endswith(MISSING_ID):
        payload = json.loads(message)
        assert payload == {
            ERROR_CODE: NOT_FOUND,
            "message": payload["message"],
            "retryable": False,
        }


@pytest.mark.asyncio
async def test_prompts_list_and_get(tmp_path: Path) -> None:
    server, _ = get_server_for_tests(settings_for(tmp_path, [str(DEMO)]))
    async with Client(server) as client:
        prompts = (await client.list_prompts()).prompts
        assert [item.name for item in prompts] == [CODE_REVIEW]
        arguments = {item.name: item.required for item in prompts[0].arguments or []}
        assert arguments == {"task": False, "files": False}

        bare = await client.get_prompt(CODE_REVIEW)
        assert bare.messages[0].content.text.startswith("# Revisión de código")
        assert "## Tarea" not in bare.messages[0].content.text

        full = await client.get_prompt(
            CODE_REVIEW, {"task": "Revisar el login {task}", "files": "src/a.py"}
        )
        text = full.messages[0].content.text
        assert "## Tarea\n\nRevisar el login {task}" in text
        assert text.rstrip().endswith("src/a.py")

        with pytest.raises(MCPError) as raised:
            await client.get_prompt(MISSING_ID)
    payload = json.loads(raised.value.error.message)
    assert payload[ERROR_CODE] == NOT_FOUND
    assert payload["retryable"] is False
    assert raised.value.error.code == -32602


@pytest.mark.asyncio
async def test_without_catalog_the_index_is_empty(tmp_path: Path) -> None:
    server, container = get_server_for_tests(settings_for(tmp_path, []))
    assert container.catalog.realm is None
    async with Client(server) as client:
        index = json.loads((await client.read_resource(CATALOG_URI)).contents[0].text)
        assert index == {
            "catalogs": [],
            "profiles": [],
            "realm": None,
            SKILLS: [],
            STEERINGS: [],
        }
        assert (await client.list_prompts()).prompts == []
        tools = (await client.list_tools()).tools
        assert len(tools) == 22


def test_mixed_realms_prevent_server_start(tmp_path: Path, make_catalog) -> None:
    organization = make_catalog("org", manifest=ORG_MANIFEST)
    settings = settings_for(tmp_path, [str(DEMO), str(organization)])
    with pytest.raises(CatalogRealmMixedError):
        create_server(settings)


def run(argv: list[str]) -> tuple[int, dict, str]:
    stdout = io.StringIO()
    stderr = io.StringIO()
    code = run_cli(argv, io.BytesIO(), stdout, stderr)
    return code, json.loads(stdout.getvalue()), stderr.getvalue()


def test_cli_validate_and_bind(tmp_path: Path, make_catalog, monkeypatch) -> None:
    monkeypatch.setenv("SDLC_MANAGER_CATALOG_PATHS", json.dumps([str(DEMO)]))
    from sdlc_manager.config import get_settings

    get_settings.cache_clear()
    try:
        code, result, _ = run([CATALOG, "validate"])
        assert code == 0
        assert result["status"] == "valid"
        assert (result["profiles"], result[STEERINGS], result[SKILLS]) == (2, 4, 1)

        broken = make_catalog("broken", files={"steerings/x.md": "sin front matter"})
        code, result, stderr = run([CATALOG, "validate", "--catalog-path", str(broken)])
        assert code == 40
        assert result[ERROR_CODE] == "CATALOG_INVALID"
        assert result["errors"][0]["path"] == "steerings/x.md"
        assert "catalogo rechazado" in stderr

        project = tmp_path / "project"
        code, result, _ = run(
            [CATALOG, "bind", PROJECT_ROOT_FLAG, str(project), PROFILE_FLAG, PYTHON_PROFILE]
        )
        assert code == 0
        assert result["binding"]["profile_id"] == PYTHON_PROFILE

        code, result, _ = run(
            [CATALOG, "bind", PROJECT_ROOT_FLAG, str(project), PROFILE_FLAG, MISSING_ID]
        )
        assert code == 40
        assert result[ERROR_CODE] == NOT_FOUND
        assert "errors" not in result

        def failing_bind(*_args: object) -> dict:
            raise PermissionError(f"denegado: {project}")

        monkeypatch.setattr("sdlc_manager.cli.bind_profile", failing_bind)
        code, result, stderr = run(
            ["catalog", "bind", PROJECT_ROOT_FLAG, str(project), PROFILE_FLAG, PYTHON_PROFILE]
        )
        assert code == 40
        assert result[ERROR_CODE] == "CATALOG_IO_ERROR"
        assert str(project) not in stderr + json.dumps(result)
    finally:
        get_settings.cache_clear()
