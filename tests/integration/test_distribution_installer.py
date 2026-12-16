"""SPEC-017: el instalador genera la config uvx y escribe Kiro a nivel global."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from sdlc_manager.infrastructure.integrations import installer as installer_module
from sdlc_manager.infrastructure.integrations import launcher
from sdlc_manager.infrastructure.integrations.installer import (
    IntegrationError,
    IntegrationInstaller,
)

SOURCE = "git+https://github.com/jorgesalazardev/SDLC-Manager@v0.1.0"
UVX = "/home/jorge/.local/bin/uvx"
EXPECTED = [UVX, "--from", SOURCE, "sdlc-manager"]


@pytest.fixture
def distributed(monkeypatch):
    """Simula SDLC Manager instalado desde git con uvx (sin clon)."""
    monkeypatch.setattr(launcher, "install_source", lambda: SOURCE)
    monkeypatch.setattr(launcher.shutil, "which", lambda name: UVX if name == "uvx" else None)

    def build(project: Path, home: Path, scope: str = "project") -> IntegrationInstaller:
        installer = IntegrationInstaller(project, scope=scope, home=home)
        installer.checkout_root = None
        return installer

    return build


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def test_distributed_install_writes_uvx_launcher_for_every_provider(
    tmp_path: Path, distributed
) -> None:
    home, project = tmp_path / "home", tmp_path / "project"
    project.mkdir()
    installer = distributed(project, home)

    report = installer.install(["kiro", "claude-code", "opencode", "codex"])

    kiro = read_json(home / ".kiro/settings/mcp.json")["mcpServers"]["sdlc-manager"]
    assert kiro == {"command": UVX, "args": EXPECTED[1:], "disabled": False}
    claude = read_json(project / ".mcp.json")["mcpServers"]["sdlc-manager"]
    assert EXPECTED == [claude["command"], *claude["args"]]
    assert read_json(project / "opencode.json")["mcp"]["servers"]["sdlc-manager"]["command"] == (
        EXPECTED
    )
    codex = read_json(project / ".sdlc-manager/providers/codex-plugin/mcp.json")
    assert codex["mcpServers"]["sdlc-manager"]["command"] == UVX
    assert codex["mcpServers"]["sdlc-manager"]["args"] == EXPECTED[1:]
    hook = (project / ".kiro/hooks/sdlc-manager-file-save.json").read_text(encoding="utf-8")
    assert f"{UVX} --from {SOURCE} sdlc-manager hook kiro" in hook
    claude_hooks = (project / ".claude/settings.local.json").read_text(encoding="utf-8")
    assert f"{UVX} --from {SOURCE} sdlc-manager hook claude-code" in claude_hooks
    assert not any("PATH" in warning for warning in report["warnings"])


def test_upgrade_replaces_previous_launcher_and_keeps_client_keys(
    tmp_path: Path, distributed
) -> None:
    home, project = tmp_path / "home", tmp_path / "project"
    project.mkdir()
    config = home / ".kiro/settings/mcp.json"
    config.parent.mkdir(parents=True)
    # Entrada del modo desarrollo (clon) con claves agregadas por el cliente.
    previous = {
        "command": "/home/jorge/.local/bin/uv",
        "args": ["run", "--directory", "/repo", "--frozen", "sdlc-manager"],
        "disabled": True,
        "autoApprove": ["health_check"],
    }
    config.write_text(json.dumps({"mcpServers": {"sdlc-manager": previous}}), encoding="utf-8")

    report = distributed(project, home).install(["kiro"])

    entry = read_json(config)["mcpServers"]["sdlc-manager"]
    assert EXPECTED == [entry["command"], *entry["args"]]
    assert entry["autoApprove"] == ["health_check"]
    # Respeta que el usuario la haya desactivado en el cliente.
    assert entry["disabled"] is True
    assert report["backups"], "la configuracion previa debe quedar respaldada"

    distributed(project, home, scope="user").uninstall(["kiro"])
    assert read_json(config) == {"mcpServers": {}}


def test_foreign_entry_with_same_name_is_never_overwritten(tmp_path: Path, distributed) -> None:
    home, project = tmp_path / "home", tmp_path / "project"
    project.mkdir()
    config = home / ".kiro/settings/mcp.json"
    config.parent.mkdir(parents=True)
    foreign = {"mcpServers": {"sdlc-manager": {"command": "node", "args": ["mio.js"]}}}
    config.write_text(json.dumps(foreign), encoding="utf-8")

    installer = distributed(project, home)
    with pytest.raises(IntegrationError, match="otra configuracion"):
        installer.install(["kiro"])
    removed = distributed(project, home, scope="user").uninstall(["kiro"])
    assert removed["status"] == "partial"
    assert any("ajena" in conflict for conflict in removed["conflicts"])

    assert read_json(config) == foreign
    assert not (project / ".kiro/hooks").exists()


def test_kiro_warns_about_project_level_entry_and_crew_copy(tmp_path: Path, distributed) -> None:
    home, project = tmp_path / "home", tmp_path / "project"
    legacy = project / ".kiro/settings/mcp.json"
    crew = home / ".kiro/crew/mcp.json"
    for path in (legacy, crew):
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"mcpServers": {"sdlc-manager": {}}}), encoding="utf-8")

    report = distributed(project, home).install(["kiro"])

    warnings = " ".join(report["warnings"])
    assert str(legacy) in warnings
    assert str(crew) in warnings
    # Los archivos de proyecto y de Crew no se tocan.
    assert read_json(legacy) == {"mcpServers": {"sdlc-manager": {}}}
    assert read_json(crew) == {"mcpServers": {"sdlc-manager": {}}}


def test_kiro_ignores_unreadable_or_unrelated_side_files(tmp_path: Path, distributed) -> None:
    home, project = tmp_path / "home", tmp_path / "project"
    (project / ".kiro/settings").mkdir(parents=True)
    (project / ".kiro/settings/mcp.json").write_text("{roto", encoding="utf-8")
    (home / ".kiro/crew").mkdir(parents=True)
    (home / ".kiro/crew/mcp.json").write_text("[]", encoding="utf-8")

    report = distributed(project, home).install(["kiro"])

    assert not any("Crew" in warning or "proyecto" in warning for warning in report["warnings"])


def test_warns_when_no_uv_is_found(tmp_path: Path, distributed, monkeypatch) -> None:
    monkeypatch.setattr(launcher.shutil, "which", lambda _name: None)
    home, project = tmp_path / "home", tmp_path / "project"
    project.mkdir()

    report = distributed(project, home).install(["claude-code"])

    entry = read_json(project / ".mcp.json")["mcpServers"]["sdlc-manager"]
    assert entry["command"] == "uvx"
    assert any("PATH" in warning for warning in report["warnings"])


def test_missing_asset_is_a_clear_integration_error() -> None:
    with pytest.raises(IntegrationError, match="asset"):
        installer_module.IntegrationInstaller._asset("integrations/no-existe.json")


def test_reinstall_refreshes_claude_hooks_from_previous_launcher(
    tmp_path: Path, distributed
) -> None:
    home, project = tmp_path / "home", tmp_path / "project"
    settings = project / ".claude/settings.local.json"
    settings.parent.mkdir(parents=True)
    old = "/usr/bin/uv --project /old/clone run --frozen sdlc-manager hook claude-code"
    previous = {
        "hooks": {
            "PostToolUse": [
                {
                    "hooks": [
                        {
                            "type": "command",
                            "command": f"{old} --format claude --event PostToolUse",
                            "statusMessage": "sdlc-manager-managed:claude",
                        },
                        {"type": "command", "command": "otro", "statusMessage": "ajeno"},
                    ]
                }
            ]
        }
    }
    settings.write_text(json.dumps(previous), encoding="utf-8")

    distributed(project, home).install(["claude-code"])

    hooks = read_json(settings)["hooks"]
    post = hooks["PostToolUse"]
    assert len(post) == 1
    assert post[0]["hooks"][0]["command"] == (
        f"{UVX} --from {SOURCE} sdlc-manager hook claude-code --format claude --event PostToolUse"
    )
    assert post[0]["hooks"][1] == {"type": "command", "command": "otro", "statusMessage": "ajeno"}
    assert len(hooks["SessionStart"]) == 1
