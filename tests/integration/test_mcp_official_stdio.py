"""SPEC-016 R3 (D-09): el punto de entrada real usa el transporte stdio oficial.

Lanza `python -m sdlc_manager` como lo haria Kiro Crew, con migraciones automaticas, y
agrega una herramienta `noisy` que hace `print()`. Todas las lineas de stdout deben ser
JSON-RPC: un `print` accidental o un log de arranque no puede romper el protocolo.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).parents[2]
NOISY_TOOL = """
import sdlc_manager.mcp.server as server_module

_register_tools = server_module._register_tools


def _register_with_noisy_tool(server, container):
    _register_tools(server, container)

    @server.tool()
    async def noisy() -> str:
        print("STRAY-STDOUT", flush=True)
        return "ok"


server_module._register_tools = _register_with_noisy_tool
"""


def _message(identifier: int | None, method: str, params: dict | None = None) -> str:
    payload: dict = {"jsonrpc": "2.0", "method": method, "params": params or {}}
    if identifier is not None:
        payload["id"] = identifier
    return json.dumps(payload) + "\n"


def test_entrypoint_stdio_keeps_stdout_for_json_rpc(tmp_path: Path) -> None:
    patch_dir = tmp_path / "patch"
    patch_dir.mkdir()
    (patch_dir / "sitecustomize.py").write_text(NOISY_TOOL, encoding="utf-8")
    env = os.environ.copy()
    env.update(
        {
            "PYTHONPATH": f"{patch_dir}{os.pathsep}{ROOT / 'src'}",
            "SDLC_MANAGER_DATABASE_URL": f"sqlite:///{tmp_path / 'official.db'}",
            "SDLC_MANAGER_POLICY_PATHS": json.dumps([str(ROOT / "knowledge" / "rules")]),
            "SDLC_MANAGER_PROJECT_ROOT": str(ROOT),
            "SDLC_MANAGER_AUTO_MIGRATE": "true",
        }
    )
    requests = (
        _message(
            1,
            "initialize",
            {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "pytest", "version": "1"},
            },
        )
        + _message(None, "notifications/initialized")
        + _message(2, "tools/list")
        + _message(3, "tools/call", {"name": "noisy", "arguments": {}})
        + _message(4, "tools/call", {"name": "health_check", "arguments": {}})
    )
    process = subprocess.Popen(
        [sys.executable, "-m", "sdlc_manager"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        cwd=ROOT,
    )
    # Evita colgar la suite si el transporte se bloquea.
    watchdog = threading.Timer(60, process.kill)
    watchdog.start()
    try:
        assert process.stdin is not None and process.stdout is not None
        process.stdin.write(requests.encode())
        process.stdin.flush()
        # Se espera cada respuesta antes de cerrar stdin: con EOF inmediato el SDK cancela
        # las peticiones en vuelo (igual que el transporte propio anterior).
        lines = [process.stdout.readline().decode() for _ in range(4)]
        process.stdin.close()  # EOF en stdin cierra el proceso sin colgarse
        assert process.wait(timeout=30) == 0
        lines += process.stdout.read().decode().splitlines()
        stderr = process.stderr.read() if process.stderr else b""
    finally:
        watchdog.cancel()
        process.kill()

    stdout = "".join(lines).encode()
    messages = [json.loads(line) for line in lines if line.strip()]
    assert all(message["jsonrpc"] == "2.0" for message in messages), stderr[-2000:]
    responses = {message["id"]: message for message in messages if "id" in message}
    assert sorted(responses) == [1, 2, 3, 4]
    assert "evaluate_gate" in {tool["name"] for tool in responses[2]["result"]["tools"]}
    assert responses[3]["result"]["isError"] is False
    assert responses[4]["result"]["isError"] is False
    assert b"STRAY-STDOUT" not in stdout
