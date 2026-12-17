"""SPEC-017: prueba real del wheel con uvx (opcional, lenta y con red la primera vez).

Se habilita con SDLC_MANAGER_RUN_DIST_TESTS=1. Construye el wheel, comprueba que
lleve los recursos y lo ejecuta con uvx desde un directorio vacio y un HOME
temporal, con un apreton de manos MCP real.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]

pytestmark = pytest.mark.skipif(
    os.environ.get("SDLC_MANAGER_RUN_DIST_TESTS") != "1" or shutil.which("uvx") is None,
    reason="La prueba de distribucion se habilita con SDLC_MANAGER_RUN_DIST_TESTS=1",
)


def test_wheel_runs_with_uvx_from_empty_directory(tmp_path: Path) -> None:
    dist = tmp_path / "dist"
    subprocess.run(
        ["uv", "build", "--wheel", "-o", str(dist)], cwd=ROOT, check=True, capture_output=True
    )
    wheel = next(dist.glob("*.whl"))
    names = zipfile.ZipFile(wheel).namelist()
    assert "sdlc_manager/_resources/knowledge/sdlc/default.yaml" in names
    assert "sdlc_manager/_resources/migrations/env.py" in names
    assert not any(name.startswith(("knowledge/", "migrations/")) for name in names)

    home, workdir = tmp_path / "home", tmp_path / "vacio"
    home.mkdir()
    workdir.mkdir()
    environment = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("SDLC_MANAGER_", "XDG_", "VIRTUAL_ENV"))
    }
    environment["HOME"] = str(home)
    messages = [
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "dist-test", "version": "0"},
            },
        },
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "create_project", "arguments": {"input": {"name": "dist"}}},
        },
    ]
    process = subprocess.Popen(
        ["uvx", "--from", str(wheel), "sdlc-manager"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        cwd=workdir,
        env=environment,
    )
    assert process.stdin is not None
    assert process.stdout is not None
    responses: dict[int, dict] = {}
    try:
        # Un mensaje a la vez: al cerrar stdin el servidor termina sin esperar llamadas en curso.
        for message in messages:
            process.stdin.write(json.dumps(message) + "\n")
            process.stdin.flush()
            while "id" in message and message["id"] not in responses:
                line = process.stdout.readline()
                assert line, process.stderr.read() if process.stderr else ""
                item = json.loads(line)  # toda linea de stdout debe ser JSON-RPC
                responses[item.get("id", -1)] = item
    finally:
        process.stdin.close()
        process.wait(timeout=60)

    assert len(responses[2]["result"]["tools"]) == 22
    assert responses[3]["result"].get("isError") is not True
    assert (home / ".local/share/sdlc-manager/sdlc_manager.db").is_file()
    assert list(workdir.iterdir()) == []
