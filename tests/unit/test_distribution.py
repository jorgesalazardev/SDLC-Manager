"""SPEC-017: recursos empaquetados, directorio de datos y lanzador uvx (en proceso)."""

from __future__ import annotations

import json
import stat
from importlib import metadata
from pathlib import Path

import pytest

from sdlc_manager import resources
from sdlc_manager.config import Settings, get_settings
from sdlc_manager.infrastructure.database.db import ensure_sqlite_directory
from sdlc_manager.infrastructure.database.migrations import run_migrations
from sdlc_manager.infrastructure.integrations import launcher
from sdlc_manager.infrastructure.integrations.launcher import (
    install_source,
    is_managed_launcher,
    runtime_command,
    strip_credentials,
)

ROOT = Path(__file__).parents[2]
GIT_URL = "https://github.com/jorgesalazardev/SDLC-Manager"


class FakeDistribution(metadata.Distribution):
    def __init__(self, direct_url: str | None, version: str = "0.1.0") -> None:
        self._direct_url = direct_url
        self._version = version

    def read_text(self, filename: str) -> str | None:
        if filename == "direct_url.json":
            return self._direct_url
        if filename == "METADATA":
            return f"Name: sdlc-manager\nVersion: {self._version}\n"
        return None

    def locate_file(self, path: str | Path) -> Path:  # pragma: no cover - no se usa
        return Path(path)


def fake_which(found: dict[str, str]):
    return lambda name: found.get(name)


# --- Recursos ---------------------------------------------------------------


def test_resource_root_in_checkout_is_the_repository() -> None:
    assert resources.resource_root() == ROOT
    assert resources.checkout_root() == ROOT
    assert resources.integrations_root() == ROOT / "integrations"


def test_resource_root_prefers_packaged_resources(tmp_path: Path, monkeypatch) -> None:
    package = tmp_path / "sdlc_manager"
    (package / "_resources" / "knowledge").mkdir(parents=True)
    (package / "_resources" / "migrations").mkdir()
    monkeypatch.setattr(resources, "files", lambda _name: package)

    assert resources.resource_root() == package / "_resources"


def test_resource_root_fails_clearly_without_resources(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(resources, "files", lambda _name: tmp_path)
    monkeypatch.setattr(resources, "__file__", str(tmp_path / "a" / "resources.py"))

    with pytest.raises(RuntimeError, match="recursos"):
        resources.resource_root()


def test_checkout_root_is_none_when_installed_as_wheel(tmp_path: Path, monkeypatch) -> None:
    site_packages = tmp_path / "site-packages"
    (site_packages / "integrations").mkdir(parents=True)
    monkeypatch.setattr(resources, "files", lambda _name: site_packages / "integrations")

    assert resources.checkout_root() is None


# --- Directorio de datos ----------------------------------------------------


@pytest.mark.parametrize(
    ("platform", "environ", "expected"),
    [
        ("linux", {}, Path("/h/.local/share/sdlc-manager")),
        ("linux", {"XDG_DATA_HOME": "/xdg"}, Path("/xdg/sdlc-manager")),
        ("linux", {"XDG_DATA_HOME": "relativa"}, Path("/h/.local/share/sdlc-manager")),
        ("darwin", {}, Path("/h/Library/Application Support/sdlc-manager")),
        ("win32", {"LOCALAPPDATA": "/local"}, Path("/local/sdlc-manager")),
        ("win32", {}, Path("/h/AppData/Local/sdlc-manager")),
    ],
)
def test_user_data_dir_per_platform(platform: str, environ: dict[str, str], expected: Path) -> None:
    assert resources.user_data_dir(environ, platform, Path("/h")) == expected


def test_user_data_dir_defaults_to_process_environment(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(resources.sys, "platform", "linux")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))

    assert resources.user_data_dir() == tmp_path / "sdlc-manager"


def test_default_database_lives_in_user_data_dir_not_in_cwd(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    data_home = tmp_path / "xdg"
    monkeypatch.setattr(resources.sys, "platform", "linux")
    monkeypatch.setenv("XDG_DATA_HOME", str(data_home))

    settings = Settings(_env_file=None)

    assert settings.database_url == f"sqlite:///{data_home.as_posix()}/sdlc-manager/sdlc_manager.db"


def test_data_dir_and_database_url_overrides(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("SDLC_MANAGER_DATA_DIR", str(tmp_path / "datos"))
    assert Settings(_env_file=None).database_url == (
        f"sqlite:///{(tmp_path / 'datos').as_posix()}/sdlc_manager.db"
    )

    monkeypatch.setenv("SDLC_MANAGER_DATABASE_URL", "sqlite:///:memory:")
    assert Settings(_env_file=None).database_url == "sqlite:///:memory:"


def test_ensure_sqlite_directory_creates_private_folder(tmp_path: Path) -> None:
    database = tmp_path / "a" / "b" / "db.sqlite"

    ensure_sqlite_directory(f"sqlite:///{database}?mode=rwc")

    assert database.parent.is_dir()
    assert stat.S_IMODE(database.parent.stat().st_mode) == 0o700


@pytest.mark.parametrize("url", ["sqlite:///:memory:", "sqlite:///", "postgresql://h/db"])
def test_ensure_sqlite_directory_ignores_non_file_urls(
    url: str, tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.chdir(tmp_path)

    ensure_sqlite_directory(url)

    assert list(tmp_path.iterdir()) == []


def test_run_migrations_ignores_project_migrations_folder(tmp_path: Path) -> None:
    project = tmp_path / "proyecto"
    # Un proyecto Java o Django puede tener su propia carpeta migrations/.
    (project / "migrations").mkdir(parents=True)
    (project / "migrations" / "env.py").write_text("raise SystemExit('ajena')\n", encoding="utf-8")
    database = tmp_path / "nuevo" / "dir" / "sdlc.db"
    settings = Settings(_env_file=None, project_root=project, database_url=f"sqlite:///{database}")

    run_migrations(settings)

    assert database.is_file()


def test_alembic_cli_uses_server_database_when_ini_has_no_url(tmp_path: Path, monkeypatch) -> None:
    from alembic import command
    from alembic.config import Config

    database = tmp_path / "cli" / "sdlc.db"
    monkeypatch.setenv("SDLC_MANAGER_DATABASE_URL", f"sqlite:///{database}")
    get_settings.cache_clear()
    try:
        config = Config(str(ROOT / "alembic.ini"))
        config.set_main_option("script_location", str(ROOT / "migrations"))
        command.upgrade(config, "head")
    finally:
        get_settings.cache_clear()

    assert database.is_file()


# --- Lanzador ---------------------------------------------------------------


def test_runtime_command_in_checkout_uses_absolute_uv_and_project() -> None:
    command = runtime_command(ROOT, which=fake_which({"uv": "/opt/uv/bin/uv"}))

    assert command == ["/opt/uv/bin/uv", "--project", str(ROOT), "run", "--frozen", "sdlc-manager"]


def test_runtime_command_installed_prefers_absolute_uvx() -> None:
    which = fake_which({"uvx": "/home/j/.local/bin/uvx", "uv": "/home/j/.local/bin/uv"})

    command = runtime_command(None, which=which, source=f"git+{GIT_URL}@v0.1.0")

    assert command == [
        "/home/j/.local/bin/uvx",
        "--from",
        f"git+{GIT_URL}@v0.1.0",
        "sdlc-manager",
    ]


def test_runtime_command_falls_back_to_uv_tool_run_and_bare_uvx() -> None:
    source = "sdlc-manager==0.1.0"
    with_uv = runtime_command(None, which=fake_which({"uv": "/bin/uv"}), source=source)
    without = runtime_command(None, which=fake_which({}), source=source)
    checkout_without_uv = runtime_command(ROOT, which=fake_which({}))

    assert with_uv == ["/bin/uv", "tool", "run", "--from", source, "sdlc-manager"]
    assert without == ["uvx", "--from", source, "sdlc-manager"]
    assert checkout_without_uv[0] == "uv"


def test_runtime_command_reads_install_source_when_not_given(monkeypatch) -> None:
    monkeypatch.setattr(launcher, "install_source", lambda: "sdlc-manager==9.9.9")

    command = runtime_command(None, which=fake_which({"uvx": "/u/uvx"}))

    assert command == ["/u/uvx", "--from", "sdlc-manager==9.9.9", "sdlc-manager"]


@pytest.mark.parametrize(
    ("direct_url", "expected"),
    [
        (
            {
                "url": GIT_URL,
                "vcs_info": {"vcs": "git", "requested_revision": "v0.1.0", "commit_id": "abc"},
            },
            f"git+{GIT_URL}@v0.1.0",
        ),
        (
            {"url": GIT_URL, "vcs_info": {"vcs": "git", "commit_id": "abc123"}},
            f"git+{GIT_URL}@abc123",
        ),
        ({"url": GIT_URL, "vcs_info": {"vcs": "git"}}, f"git+{GIT_URL}"),
        (
            {
                "url": "https://user:token@github.com/x/y",
                "vcs_info": {"vcs": "git", "commit_id": "c"},
            },
            "git+https://github.com/x/y@c",
        ),
        (
            {"url": "file:///tmp/sdlc_manager-0.1.0-py3-none-any.whl", "archive_info": {}},
            "sdlc-manager @ file:///tmp/sdlc_manager-0.1.0-py3-none-any.whl",
        ),
        ({"vcs_info": {"vcs": "git"}}, "sdlc-manager==0.1.0"),
    ],
)
def test_install_source_from_direct_url(direct_url: dict[str, object], expected: str) -> None:
    assert install_source(FakeDistribution(json.dumps(direct_url))) == expected


def test_install_source_without_or_with_invalid_direct_url() -> None:
    assert install_source(FakeDistribution(None, "1.2.3")) == "sdlc-manager==1.2.3"
    assert install_source(FakeDistribution("{no es json")) == "sdlc-manager==0.1.0"
    assert install_source(FakeDistribution("[]")) == "sdlc-manager==0.1.0"


def test_install_source_when_package_metadata_is_missing(monkeypatch) -> None:
    def missing(_name: str) -> metadata.Distribution:
        raise metadata.PackageNotFoundError("sdlc-manager")

    monkeypatch.setattr(launcher.metadata, "distribution", missing)

    assert install_source() == "sdlc-manager"


def test_install_source_keeps_subdirectory() -> None:
    direct_url = {
        "url": GIT_URL,
        "vcs_info": {"vcs": "git", "commit_id": "c1"},
        "subdirectory": "paquete",
    }

    assert install_source(FakeDistribution(json.dumps(direct_url))) == (
        f"git+{GIT_URL}@c1#subdirectory=paquete"
    )


def test_strip_credentials_keeps_ssh_user() -> None:
    assert strip_credentials("ssh://git@github.com/x/y.git") == "ssh://git@github.com/x/y.git"
    assert strip_credentials("https://TOKEN@github.com/x/y") == "https://github.com/x/y"


@pytest.mark.parametrize("value", ["", "."])
def test_empty_data_dir_falls_back_to_user_data_dir(
    value: str, tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(resources.sys, "platform", "linux")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.setenv("SDLC_MANAGER_DATA_DIR", value)

    assert Settings(_env_file=None).database_url == (
        f"sqlite:///{tmp_path.as_posix()}/sdlc-manager/sdlc_manager.db"
    )


def test_relative_data_dir_becomes_absolute(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SDLC_MANAGER_DATA_DIR", "datos")

    assert Settings(_env_file=None).database_url == (
        f"sqlite:///{(tmp_path / 'datos').resolve().as_posix()}/sdlc_manager.db"
    )


def test_strip_credentials_keeps_host_and_port() -> None:
    assert strip_credentials("https://u:p@git.example.com:8443/r.git") == (
        "https://git.example.com:8443/r.git"
    )
    assert strip_credentials(GIT_URL) == GIT_URL


@pytest.mark.parametrize(
    ("entry", "managed"),
    [
        ({"command": "uv", "args": ["--project", "/r", "run", "--frozen", "sdlc-manager"]}, True),
        ({"command": "/home/j/.local/bin/uvx", "args": ["--from", "x", "sdlc-manager"]}, True),
        ({"command": "C:\\uv\\uvx.exe", "args": ["--from", "x", "sdlc-manager"]}, True),
        ({"command": ["/bin/uv", "run", "sdlc-manager"], "type": "local"}, True),
        ({"command": "sdlc-manager"}, True),
        ({"command": "node", "args": ["server.js"]}, False),
        ({"command": "uvx", "args": ["otro-mcp"]}, False),
        ({"command": "uvx", "args": "sdlc-manager"}, False),
        ({"command": ["uvx", 3]}, False),
        ({"command": []}, False),
        ({"url": "https://mcp.example.com"}, False),
        ("sdlc-manager", False),
    ],
)
def test_is_managed_launcher(entry: object, managed: bool) -> None:
    assert is_managed_launcher(entry) is managed
