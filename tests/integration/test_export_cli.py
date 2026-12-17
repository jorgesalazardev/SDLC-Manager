"""CLI sdlc-manager export en proceso: salida JSON, errores D-10 y codigos (SPEC-015)."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from sdlc_manager import cli
from sdlc_manager.cli import CliExitCode, run_cli
from sdlc_manager.config import get_settings
from sdlc_manager.domain.errors import ErrorCode, SdlcError

ERROR_CODE = "error_code"
MESSAGE = "message"
STATUS = "status"
APPLY = "apply"
CODEX = "codex"
HOOK_PHASE = "--hook-phase"

ERROR_KEYS = {ERROR_CODE, MESSAGE, "retryable"}
EXPORT = "export"
CATALOG_FLAG = "--catalog-path"
ROOT_FLAG = "--project-root"


@pytest.fixture(autouse=True)
def fresh_settings():
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def _run(argv: list[str]) -> tuple[int, dict, str]:
    stdout, stderr = io.StringIO(), io.StringIO()
    code = run_cli(argv, io.BytesIO(), stdout, stderr)
    return code, json.loads(stdout.getvalue()), stderr.getvalue()


def _args(command: str, client: str, catalog: Path, project: Path, *extra: str) -> list[str]:
    return [EXPORT, command, client, CATALOG_FLAG, str(catalog), ROOT_FLAG, str(project), *extra]


def test_export_cycle_through_cli(export_catalog, tmp_path: Path, isolated_user_dirs: Path) -> None:
    catalog = export_catalog()
    project = tmp_path / "proyecto"
    project.mkdir()
    code, plan, _ = _run(_args("plan", "kiro", catalog, project, "--target", "global"))
    assert code == CliExitCode.INFO
    assert plan[STATUS] == "planned"
    code, dry, _ = _run(_args(APPLY, CODEX, catalog, project, "--dry-run", "--no-hooks"))
    assert (code, dry[STATUS]) == (CliExitCode.INFO, "planned")
    assert not (project / "AGENTS.md").exists()
    code, applied, _ = _run(_args(APPLY, CODEX, catalog, project, HOOK_PHASE, "testing"))
    assert (code, applied[STATUS]) == (CliExitCode.INFO, "applied")
    hooks = (project / ".codex" / "hooks.json").read_text(encoding="utf-8")
    assert "--phase testing" in hooks
    code, status, _ = _run(_args(STATUS, CODEX, catalog, project, HOOK_PHASE, "testing"))
    assert {item["state"] for item in status["files"]} == {"in_sync"}
    code, removed, _ = _run(_args("remove", CODEX, catalog, project))
    assert (code, removed[STATUS]) == (CliExitCode.INFO, "removed")
    code, fallback, _ = _run(_args("plan", "kiro", catalog, project, "--cli-fallback"))
    assert code == CliExitCode.INFO
    assert fallback["warnings"]


def test_export_errors_are_d10_json(
    export_catalog, tmp_path: Path, isolated_user_dirs: Path
) -> None:
    catalog = export_catalog()
    project = tmp_path / "proyecto"
    project.mkdir()
    (project / "AGENTS.md").write_text("<!-- sdlc-manager-export:start -->\n", encoding="utf-8")
    code, payload, stderr = _run(_args(APPLY, CODEX, catalog, project))
    assert code == CliExitCode.REJECTED
    assert set(payload) == ERROR_KEYS
    assert payload[ERROR_CODE] == ErrorCode.EXPORT_CONFLICT.value
    assert str(tmp_path) not in payload[MESSAGE]
    assert "exportacion rechazada" in stderr
    code, phase, _ = _run(_args("plan", CODEX, catalog, project, HOOK_PHASE, "Mala;"))
    assert (code, phase[ERROR_CODE]) == (CliExitCode.REJECTED, "INVALID_ARGUMENT")
    code, relative, _ = _run([EXPORT, "plan", CODEX, CATALOG_FLAG, "relativa"])
    assert (code, relative[ERROR_CODE]) == (CliExitCode.REJECTED, "CATALOG_INVALID")


def test_export_retryable_and_filesystem_errors(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def retryable(*_: object) -> dict:
        raise SdlcError(ErrorCode.INTERNAL_ERROR, "ocupado", retryable=True)

    monkeypatch.setattr(cli, "execute_export", retryable)
    code, payload, _ = _run([EXPORT, "plan", "kiro"])
    assert (code, payload["retryable"]) == (CliExitCode.ERROR_RETRYABLE, True)

    def disk_error(*_: object) -> dict:
        raise PermissionError(f"{tmp_path}/secreto")

    monkeypatch.setattr(cli, "execute_export", disk_error)
    code, payload, stderr = _run([EXPORT, STATUS, "kiro"])
    assert code == CliExitCode.ERROR_FATAL
    assert payload[ERROR_CODE] == ErrorCode.INTERNAL_ERROR.value
    assert str(tmp_path) not in payload[MESSAGE] + stderr


def test_export_parser_and_configuration_errors_are_json(
    monkeypatch: pytest.MonkeyPatch, isolated_user_dirs: Path
) -> None:
    code, invalid, stderr = _run([EXPORT, "plan", "desconocido"])
    assert code == CliExitCode.REJECTED
    assert set(invalid) == ERROR_KEYS
    assert "usage:" not in stderr

    monkeypatch.setenv("SDLC_MANAGER_CATALOG_PATHS", "no-es-json")
    code, malformed, stderr = _run([EXPORT, "plan", CODEX])
    assert code == CliExitCode.REJECTED
    assert set(malformed) == ERROR_KEYS
    assert "Traceback" not in stderr
    assert str(isolated_user_dirs) not in malformed[MESSAGE] + stderr


def test_context_hook_rejects_mismatched_catalog_before_storage(
    export_catalog, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, isolated_user_dirs: Path
) -> None:
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.setenv("SDLC_MANAGER_CATALOG_PATHS", json.dumps([str(export_catalog())]))
    code, payload, stderr = _run(
        [
            "context",
            "--phase",
            "development",
            "--project-root",
            str(project),
            "--expect-realm",
            "organization/acme",
            "--expect-catalog",
            "test-personal",
            "--format",
            "hook",
        ]
    )
    assert code == CliExitCode.REJECTED
    assert payload[ERROR_CODE] == ErrorCode.REALM_MISMATCH.value
    assert set(payload) == ERROR_KEYS
    assert str(isolated_user_dirs) not in json.dumps(payload) + stderr
