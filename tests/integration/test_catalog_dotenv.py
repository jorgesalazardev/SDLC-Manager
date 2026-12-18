"""SPEC-013, D-43: el .env del proyecto no decide el catalogo ni el ambito sin opt-in."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from sdlc_manager import __main__ as entrypoint
from sdlc_manager.cli import run_cli
from sdlc_manager.config import get_settings

DEMO = '["builtin:catalog-demo"]'
OPT_IN = "SDLC_MANAGER_DOTENV_CATALOG"
DATA_DIR_ENV = "SDLC_MANAGER_DATA_DIR"
CATALOG_PATHS_ENV = "SDLC_MANAGER_CATALOG_PATHS"
REALM = "realm"


@pytest.fixture
def projects(tmp_path: Path, monkeypatch) -> tuple[Path, Path]:
    """Dos proyectos: A sin .env y B con un .env que selecciona el catalogo de ejemplo."""
    a = tmp_path / "project-a"
    b = tmp_path / "project-b"
    a.mkdir()
    b.mkdir()
    (b / ".env").write_text(f"{CATALOG_PATHS_ENV}={DEMO}\n", encoding="utf-8")
    monkeypatch.delenv(CATALOG_PATHS_ENV, raising=False)
    monkeypatch.delenv(OPT_IN, raising=False)
    monkeypatch.setenv(DATA_DIR_ENV, str(tmp_path / "data"))
    return a, b


def validate_in(project: Path, monkeypatch) -> dict:
    monkeypatch.chdir(project)
    get_settings.cache_clear()
    stdout = io.StringIO()
    try:
        run_cli(["catalog", "validate"], io.BytesIO(), stdout, io.StringIO())
    finally:
        get_settings.cache_clear()
    return json.loads(stdout.getvalue())


def test_dotenv_does_not_select_the_catalog_in_the_cli(projects, monkeypatch) -> None:
    a, b = projects
    assert validate_in(a, monkeypatch)[REALM] is None
    assert validate_in(b, monkeypatch)[REALM] is None


def test_dotenv_does_not_select_the_catalog_in_the_server(projects, monkeypatch) -> None:
    _, b = projects
    monkeypatch.chdir(b)
    monkeypatch.setattr(entrypoint, "run_server", lambda server: served.append(server))
    served: list[object] = []
    get_settings.cache_clear()
    try:
        assert entrypoint.main([]) == 0
    finally:
        get_settings.cache_clear()
    assert len(served) == 1
    # Sin catalogo la base queda en la ruta de siempre, con identidad sin-catalogo.
    import sqlite3

    data = Path(os.environ[DATA_DIR_ENV])
    with sqlite3.connect(data / "sdlc_manager.db") as connection:
        assert connection.execute("SELECT IDENTIDAD FROM TAMBITOALMACEN").fetchone()[0] == (
            "sin-catalogo"
        )
    assert not (data / "personal").exists()


def test_process_environment_opt_in_enables_dotenv_catalog(projects, monkeypatch) -> None:
    a, b = projects
    monkeypatch.setenv(OPT_IN, "1")
    assert validate_in(b, monkeypatch)[REALM] == {"kind": "personal", "organization_id": None}
    assert validate_in(a, monkeypatch)[REALM] is None


def test_opt_in_written_in_dotenv_does_not_count(projects, monkeypatch) -> None:
    _, b = projects
    (b / ".env").write_text(f"{OPT_IN}=1\n{CATALOG_PATHS_ENV}={DEMO}\n", encoding="utf-8")
    assert validate_in(b, monkeypatch)[REALM] is None


def test_process_environment_wins_over_dotenv(projects, monkeypatch) -> None:
    _, b = projects
    monkeypatch.setenv(CATALOG_PATHS_ENV, DEMO)
    assert validate_in(b, monkeypatch)["catalogs"] == ["demo-personal"]


def test_subprocess_startup_ignores_project_dotenv(projects, tmp_path: Path) -> None:
    a, b = projects
    env = {k: v for k, v in os.environ.items() if not k.startswith("SDLC_MANAGER_")}
    env[DATA_DIR_ENV] = str(tmp_path / "data")
    outputs = []
    for project in (a, b):
        done = subprocess.run(
            [sys.executable, "-m", "sdlc_manager", "catalog", "validate"],
            cwd=project,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert done.returncode == 0
        outputs.append(json.loads(done.stdout)[REALM])
    assert outputs == [None, None]


def test_dotenv_project_root_cannot_redirect_a_project_catalog(projects, monkeypatch) -> None:
    a, _ = projects
    other = a.parent / "other"
    for root, catalog_id in ((a, "catalogo-a"), (other, "catalogo-other")):
        target = root / "catalogs" / "equipo"
        target.mkdir(parents=True)
        manifest = "id: " + catalog_id + '\nkind: personal\nversion: "1"\n'
        (target / "catalog.yaml").write_text(manifest, encoding="utf-8")
    with (a / ".env").open("a", encoding="utf-8") as handle:
        handle.write(f"SDLC_MANAGER_PROJECT_ROOT={other}\n")
    monkeypatch.setenv(CATALOG_PATHS_ENV, '["project:catalogs/equipo"]')
    assert validate_in(a, monkeypatch)["catalogs"] == ["catalogo-a"]


BROKEN = CATALOG_PATHS_ENV + "=[roto"
SETTINGS_ERROR = "SettingsError"


def write_broken_dotenv(project: Path) -> None:
    (project / ".env").write_text(BROKEN + "\n", encoding="utf-8")


def test_malformed_dotenv_catalog_does_not_break_the_cli(projects, monkeypatch) -> None:
    a, _ = projects
    write_broken_dotenv(a)
    monkeypatch.setenv(CATALOG_PATHS_ENV, DEMO)
    assert validate_in(a, monkeypatch)["catalogs"] == ["demo-personal"]


def test_malformed_dotenv_catalog_does_not_break_the_server(projects, monkeypatch) -> None:
    a, _ = projects
    write_broken_dotenv(a)
    monkeypatch.setenv(CATALOG_PATHS_ENV, DEMO)
    monkeypatch.chdir(a)
    served: list[object] = []
    monkeypatch.setattr(entrypoint, "run_server", served.append)
    get_settings.cache_clear()
    try:
        assert entrypoint.main([]) == 0
    finally:
        get_settings.cache_clear()
    assert len(served) == 1


def test_malformed_dotenv_catalog_does_not_break_subprocess_startups(
    projects, tmp_path: Path
) -> None:
    a, _ = projects
    write_broken_dotenv(a)
    env = {k: v for k, v in os.environ.items() if not k.startswith("SDLC_MANAGER_")}
    env[DATA_DIR_ENV] = str(tmp_path / "data")
    env[CATALOG_PATHS_ENV] = DEMO
    cli = subprocess.run(
        [sys.executable, "-m", "sdlc_manager", "catalog", "validate"],
        cwd=a,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert cli.returncode == 0
    assert json.loads(cli.stdout)["catalogs"] == ["demo-personal"]
    # Se valida el arranque por la base creada. stdin permanece abierto porque el
    # transporte stdio mantiene el proceso activo hasta cerrar el cliente.
    server = subprocess.Popen(
        [sys.executable, "-m", "sdlc_manager"],
        cwd=a,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    database = tmp_path / "data" / "personal" / "sdlc_manager.db"
    deadline = time.monotonic() + 15
    try:
        while time.monotonic() < deadline and server.poll() is None and not database.is_file():
            time.sleep(0.05)
        assert server.poll() is None, "El servidor termino durante el arranque"
        assert database.is_file(), "El servidor no completo la inicializacion de la base"
    finally:
        if server.poll() is None:
            server.terminate()
            try:
                server.wait(timeout=3)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()
        stderr = server.stderr.read() if server.stderr else b""
    assert SETTINGS_ERROR.encode() not in stderr


def test_malformed_dotenv_catalog_fails_with_process_opt_in(projects, tmp_path: Path) -> None:
    a, _ = projects
    write_broken_dotenv(a)
    env = {k: v for k, v in os.environ.items() if not k.startswith("SDLC_MANAGER_")}
    env[DATA_DIR_ENV] = str(tmp_path / "data")
    env[OPT_IN] = "1"
    done = subprocess.run(
        [sys.executable, "-m", "sdlc_manager", "catalog", "validate"],
        cwd=a,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 1
    assert SETTINGS_ERROR in done.stderr
