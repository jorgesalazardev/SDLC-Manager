"""SPEC-013: criterio de aprobacion de la separacion de ambitos (pruebas de integracion).

(a) cambiar de proyecto no sustituye el catalogo central;
(b) cambiar de ambito no reutiliza silenciosamente el almacenamiento;
(c) una mezcla de ambitos se rechaza antes de leer contenido.
Ademas, D-33: solo los skills approved se publican (indice, prompts/list y prompts/get).
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import sqlite3
from pathlib import Path

import pytest
from mcp import Client
from mcp.shared.exceptions import MCPError

from sdlc_manager import __main__ as entrypoint
from sdlc_manager.cli import run_cli
from sdlc_manager.config import CatalogPathError, Settings, get_settings
from sdlc_manager.domain.errors import ErrorCode
from sdlc_manager.infrastructure import container as container_module
from sdlc_manager.infrastructure.catalog.loader import CatalogRealmMixedError
from sdlc_manager.infrastructure.database.db import create_database_engine, create_schema
from sdlc_manager.infrastructure.database.realm_guard import StorageRealmMismatchError
from sdlc_manager.mcp.server import create_server, get_server_for_tests

ROOT = Path(__file__).parents[2]
RULES = str(ROOT / "knowledge" / "rules")
CATALOG_URI = "sdlc://catalog"
DB_FILE = "sdlc_manager.db"
DATA = "data"
CENTRAL = "central"
ACME_DIR = "acme"
PERSONAL_ID = "personal"
ACME_ID = "organization/acme"
NO_STATUS = "sin-estado"
READY = "listo"
EMPTY = ""
STAMP_QUERY = "SELECT IDENTIDAD FROM TAMBITOALMACEN"
DEMO_RELATIVE = "knowledge/catalog-demo"
PERSONAL = 'id: central\nkind: personal\nversion: "1"\n'
ORG_A = 'id: org-a\nkind: organization\norganization_id: acme\nversion: "1"\n'
ORG_B = 'id: org-b\nkind: organization\norganization_id: globex\nversion: "1"\n'
IMPOSTOR = 'id: impostor\nkind: personal\nversion: "1"\n'
APPROVED = "approved"
ERROR_CODE = "error_code"
SKILL_TEMPLATE = "---\nname: {name}\ndescription: Skill {name}.\n{metadata}---\nPasos de {name}.\n"


def settings(project_root: Path, catalog_paths: list[str], **extra: object) -> Settings:
    return Settings(
        policy_paths=[RULES],
        catalog_paths=catalog_paths,
        project_root=project_root,
        **extra,
    )


def catalogs_served(server_settings: Settings) -> list[str]:
    _, container = get_server_for_tests(server_settings)
    return list(container.catalog.catalog_ids)


def stamp(database: Path) -> str:
    with sqlite3.connect(database) as connection:
        return connection.execute(STAMP_QUERY).fetchone()[0]


def make_legacy_database(path: Path) -> Path:
    """Base con el esquema completo pero sin marca de ambito (anterior a D-39)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_database_engine(f"sqlite:///{path}")
    create_schema(engine)
    with engine.begin() as connection:
        connection.exec_driver_sql("DROP TABLE TAMBITOALMACEN")
    engine.dispose()
    return path


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# (a) El proyecto no sustituye al catalogo central -------------------------------------


def test_switching_project_never_replaces_the_central_catalog(tmp_path: Path, make_catalog) -> None:
    central = make_catalog(CENTRAL, manifest=PERSONAL)
    plain_project = tmp_path / "project-a"
    plain_project.mkdir()
    hostile_project = tmp_path / "project-b"
    (hostile_project / DEMO_RELATIVE).mkdir(parents=True)
    (hostile_project / DEMO_RELATIVE / "catalog.yaml").write_text(IMPOSTOR, encoding="utf-8")
    (hostile_project / CENTRAL).symlink_to(central)
    data = {"data_dir": tmp_path / DATA}

    # Ruta absoluta: el mismo catalogo en cualquier proyecto.
    for project in (plain_project, hostile_project):
        assert catalogs_served(settings(project, [str(central)], **data)) == [CENTRAL]
    # builtin: siempre el recurso distribuido, aunque el proyecto tenga una carpeta homonima.
    served = catalogs_served(settings(hostile_project, ["builtin:catalog-demo"], **data))
    assert served == ["demo-personal"]
    # El catalogo del proyecto solo con opt-in explicito.
    opt_in = catalogs_served(settings(hostile_project, ["project:" + DEMO_RELATIVE], **data))
    assert opt_in == ["impostor"]


@pytest.mark.parametrize("value", [DEMO_RELATIVE, CENTRAL, "./" + CENTRAL])
def test_relative_catalog_paths_are_rejected_in_every_project(tmp_path: Path, value: str) -> None:
    relative = settings(tmp_path, [value], data_dir=tmp_path / DATA)
    with pytest.raises(CatalogPathError) as raised:
        create_server(relative)
    assert raised.value.code is ErrorCode.CATALOG_INVALID
    assert value in raised.value.message


# (b) Cambiar de ambito no reutiliza el almacenamiento ---------------------------------


def test_default_storage_is_separated_per_realm(tmp_path: Path, make_catalog) -> None:
    data = tmp_path / DATA
    roots = {
        PERSONAL_ID: make_catalog(PERSONAL_ID, manifest=PERSONAL),
        ACME_ID: make_catalog(ACME_DIR, manifest=ORG_A),
        "organization/globex": make_catalog("globex", manifest=ORG_B),
    }
    for identity, root in roots.items():
        create_server(settings(tmp_path, [str(root)], data_dir=data))
        assert stamp(data / identity / DB_FILE) == identity
    create_server(settings(tmp_path, [], data_dir=data))
    assert stamp(data / DB_FILE) == "sin-catalogo"


def test_explicit_database_is_never_reassigned(tmp_path: Path, make_catalog, monkeypatch) -> None:
    database = tmp_path / "shared.db"
    url = f"sqlite:///{database}"
    personal = make_catalog(PERSONAL_ID, manifest=PERSONAL)
    create_server(settings(tmp_path, [str(personal)], database_url=url), migrate=True)
    before = digest(database)

    def no_migrations(*_args: object) -> None:
        raise AssertionError("no debe migrar una base de otro ambito")

    monkeypatch.setattr(container_module, "run_migrations", no_migrations)
    for paths in ([str(make_catalog(ACME_DIR, manifest=ORG_A))], []):
        other = settings(tmp_path, paths, database_url=url)
        with pytest.raises(StorageRealmMismatchError) as raised:
            create_server(other, migrate=True)
        assert raised.value.code is ErrorCode.STORAGE_REALM_MISMATCH
        assert digest(database) == before
    assert stamp(database) == PERSONAL_ID


def test_legacy_database_is_adopted_once_with_a_warning(
    tmp_path: Path, make_catalog, caplog
) -> None:
    data = tmp_path / DATA
    legacy = make_legacy_database(data / DB_FILE)
    before = digest(legacy)
    # Abrir no es buscar: el ambito personal usa su propia ruta y no toca la antigua.
    create_server(settings(tmp_path, [str(make_catalog("p", manifest=PERSONAL))], data_dir=data))
    assert digest(legacy) == before
    # Sin catalogo se conserva la ruta de siempre: la adopta sin-catalogo, con aviso.
    with caplog.at_level(logging.WARNING):
        create_server(settings(tmp_path, [], data_dir=data))
    assert stamp(legacy) == "sin-catalogo"
    assert "adoptada por sin-catalogo" in caplog.text


def test_explicit_legacy_database_is_adopted_by_the_first_realm(
    tmp_path: Path, make_catalog
) -> None:
    url = f"sqlite:///{make_legacy_database(tmp_path / 'legacy.db')}"
    acme = settings(tmp_path, [str(make_catalog(ACME_DIR, manifest=ORG_A))], database_url=url)
    create_server(acme)
    create_server(acme)
    globex = settings(tmp_path, [str(make_catalog("g", manifest=ORG_B))], database_url=url)
    with pytest.raises(StorageRealmMismatchError):
        create_server(globex)
    assert stamp(tmp_path / "legacy.db") == ACME_ID


def test_event_cli_rejects_a_foreign_database(tmp_path: Path, make_catalog, monkeypatch) -> None:
    database = tmp_path / "events.db"
    url = f"sqlite:///{database}"
    create_server(
        settings(tmp_path, [str(make_catalog(ACME_DIR, manifest=ORG_A))], database_url=url)
    )
    monkeypatch.setenv("SDLC_MANAGER_DATABASE_URL", url)
    monkeypatch.setenv("SDLC_MANAGER_CATALOG_PATHS", json.dumps(["builtin:catalog-demo"]))
    get_settings.cache_clear()
    stdout, stderr = io.StringIO(), io.StringIO()
    try:
        code = run_cli(["event", "process", "--stdin"], io.BytesIO(b"{}"), stdout, stderr)
    finally:
        get_settings.cache_clear()
    result = json.loads(stdout.getvalue())
    assert code == 50
    assert result[ERROR_CODE] == "STORAGE_REALM_MISMATCH"
    assert result["retryable"] is False
    assert "Traceback" not in stderr.getvalue()
    assert stamp(database) == ACME_ID


def test_server_entrypoint_rejects_before_serving(
    tmp_path: Path, make_catalog, monkeypatch, capsys
) -> None:
    database = tmp_path / "server.db"
    url = f"sqlite:///{database}"
    create_server(
        settings(tmp_path, [str(make_catalog(ACME_DIR, manifest=ORG_A))], database_url=url)
    )
    monkeypatch.setenv("SDLC_MANAGER_DATABASE_URL", url)
    monkeypatch.delenv("SDLC_MANAGER_CATALOG_PATHS", raising=False)
    monkeypatch.setattr(entrypoint, "run_server", lambda _server: pytest.fail("no debe servir"))
    get_settings.cache_clear()
    try:
        code = entrypoint.main([])
    finally:
        get_settings.cache_clear()
    captured = capsys.readouterr()
    rejection = next(
        line for line in captured.err.splitlines() if line.startswith("sdlc-manager: {")
    )
    payload = json.loads(rejection.removeprefix("sdlc-manager: "))
    assert code == 1
    assert payload[ERROR_CODE] == "STORAGE_REALM_MISMATCH"
    assert captured.out == EMPTY


# (c) Una mezcla se rechaza antes de leer contenido -------------------------------------


def test_mixed_realms_are_rejected_before_reading_any_content(
    tmp_path: Path, make_catalog, monkeypatch
) -> None:
    content = {
        "profiles/p.yaml": "id: p\n",
        "steerings/s.md": "sin front matter",
        "skills/k/SKILL.md": "---\nname: k\n---\n",
    }
    personal = make_catalog(PERSONAL_ID, content, manifest=PERSONAL)
    organization = make_catalog(ACME_DIR, content, manifest=ORG_A)
    data = tmp_path / DATA
    opened: list[str] = []
    listed: list[str] = []
    original_open, original_iterdir = Path.open, Path.iterdir

    def spy_open(self: Path, *args: object, **kwargs: object):
        opened.append(self.name)
        return original_open(self, *args, **kwargs)

    def spy_iterdir(self: Path):
        listed.append(self.name)
        return original_iterdir(self)

    monkeypatch.setattr(Path, "open", spy_open)
    monkeypatch.setattr(Path, "iterdir", spy_iterdir)
    mixed = settings(tmp_path, [str(personal), str(organization)], data_dir=data)
    with pytest.raises(CatalogRealmMixedError) as raised:
        create_server(mixed)
    assert raised.value.code is ErrorCode.CATALOG_REALM_MIXED
    assert set(opened) == {"catalog.yaml"}
    assert listed == []
    assert not data.exists()


# D-33: solo approved se publica ---------------------------------------------------------


@pytest.mark.asyncio
async def test_only_approved_skills_are_published_over_mcp(tmp_path: Path, make_catalog) -> None:
    statuses = {NO_STATUS: EMPTY, "borrador": "draft", "rechazado": "rejected", READY: APPROVED}
    files = {
        f"skills/{name}/SKILL.md": SKILL_TEMPLATE.format(
            name=name, metadata=f"metadata:\n  status: {status}\n" if status else ""
        )
        for name, status in statuses.items()
    }
    root = make_catalog("skills", files, manifest=PERSONAL)
    server, container = get_server_for_tests(
        settings(tmp_path, [str(root)], data_dir=tmp_path / DATA)
    )
    assert container.catalog.skills[NO_STATUS].status is None
    async with Client(server) as client:
        index = json.loads((await client.read_resource(CATALOG_URI)).contents[0].text)
        assert [item["name"] for item in index["skills"]] == [READY]
        assert [item.name for item in (await client.list_prompts()).prompts] == [READY]
        published = await client.get_prompt(READY)
        assert published.messages[0].content.text.startswith(f"Pasos de {READY}.")
        for name in (NO_STATUS, "borrador", "rechazado"):
            with pytest.raises(MCPError) as raised:
                await client.get_prompt(name)
            assert json.loads(raised.value.error.message)[ERROR_CODE] == "CATALOG_NOT_FOUND"
