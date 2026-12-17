"""SPEC-013 (D-39, D-40, D-42): marca de ambito de la base y rutas del catalogo."""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy.exc import IntegrityError

from sdlc_manager.config import CatalogPathError, Settings, get_settings
from sdlc_manager.domain.catalog import NO_CATALOG_IDENTITY, Realm, storage_identity
from sdlc_manager.domain.errors import ErrorCode
from sdlc_manager.infrastructure.catalog.loader import CatalogLoader, CatalogLoadError
from sdlc_manager.infrastructure.database import realm_guard
from sdlc_manager.infrastructure.database.db import create_database_engine
from sdlc_manager.infrastructure.database.migrations import run_migrations
from sdlc_manager.infrastructure.database.realm_guard import (
    StorageRealmMismatchError,
    StorageRealmUnclaimedError,
    claim_storage_realm,
)

PERSONAL = "personal"
ACME = "organization/acme"
STAMP_QUERY = "SELECT IDENTIDAD FROM TAMBITOALMACEN"
ORG_MANIFEST = 'id: org-a\nkind: organization\norganization_id: acme\nversion: "1"\n'
ROOT = Path(__file__).parents[2]
MIGRATIONS_DIR = "migrations"
SCRIPT_LOCATION = "script_location"
ORGANIZATION = "organization"
ORG_DIR = "org"
HEAD = "head"
DB_FILE = "sdlc_manager.db"


def stored(database: Path) -> list[str]:
    with sqlite3.connect(database) as connection:
        return [row[0] for row in connection.execute(STAMP_QUERY)]


def engine_for(database: Path):
    return create_database_engine(f"sqlite:///{database}")


def test_identities_distinguish_every_realm() -> None:
    acme = Realm(kind=ORGANIZATION, organization_id="acme")
    globex = Realm(kind=ORGANIZATION, organization_id="globex")
    assert storage_identity(Realm(kind=PERSONAL)) == PERSONAL
    assert storage_identity(acme) == ACME
    assert storage_identity(globex) == "organization/globex"
    assert storage_identity(None) == NO_CATALOG_IDENTITY
    assert NO_CATALOG_IDENTITY == "sin-catalogo"


def test_default_database_url_per_realm(tmp_path: Path) -> None:
    base = Settings(_env_file=None, data_dir=tmp_path)
    expected_root = tmp_path.resolve()
    assert base.database_url_for(None) == f"sqlite:///{expected_root}/{DB_FILE}"
    personal = base.database_url_for(Realm(kind=PERSONAL))
    assert personal == f"sqlite:///{expected_root}/personal/{DB_FILE}"
    acme = base.database_url_for(Realm(kind=ORGANIZATION, organization_id="acme"))
    assert acme == f"sqlite:///{expected_root}/organization/acme/{DB_FILE}"
    explicit = Settings(_env_file=None, database_url="sqlite:///:memory:")
    assert explicit.database_url_for(Realm(kind=PERSONAL)) == "sqlite:///:memory:"


def test_claim_is_idempotent_and_never_reassigns(tmp_path: Path) -> None:
    database = tmp_path / "realm.db"
    engine = engine_for(database)
    claim_storage_realm(engine, PERSONAL)
    claim_storage_realm(engine, PERSONAL)
    with pytest.raises(StorageRealmMismatchError) as raised:
        claim_storage_realm(engine, ACME)
    assert raised.value.code is ErrorCode.STORAGE_REALM_MISMATCH
    assert raised.value.stored == PERSONAL
    assert raised.value.expected == ACME
    assert str(database) not in raised.value.message
    assert stored(database) == [PERSONAL]


def test_concurrent_adoption_has_a_single_winner(tmp_path: Path) -> None:
    database = tmp_path / "race.db"
    with sqlite3.connect(database) as connection:
        connection.execute("CREATE TABLE TPROYECTO (CPROYECTO TEXT)")
    barrier = threading.Barrier(4)
    outcomes: dict[str, str] = {}

    def contender(identity: str) -> None:
        engine = engine_for(database)
        barrier.wait()
        try:
            claim_storage_realm(engine, identity)
            outcomes[identity] = "won"
        except StorageRealmMismatchError:
            outcomes[identity] = "lost"
        finally:
            engine.dispose()

    identities = [PERSONAL, ACME, "organization/globex", NO_CATALOG_IDENTITY]
    threads = [threading.Thread(target=contender, args=(item,)) for item in identities]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    winners = [identity for identity, outcome in outcomes.items() if outcome == "won"]
    assert len(outcomes) == len(identities)
    assert len(winners) == 1
    assert stored(database) == winners


def test_generic_dialect_path_and_lost_race(tmp_path: Path, monkeypatch) -> None:
    database = tmp_path / "generic.db"
    engine = engine_for(database)
    monkeypatch.setattr(engine.dialect, "name", "postgresql")
    claim_storage_realm(engine, PERSONAL)
    assert stored(database) == [PERSONAL]

    def lost_race(*_args: object) -> None:
        raise IntegrityError("INSERT", {}, Exception("duplicado"))

    monkeypatch.setattr(realm_guard, "_claim", lost_race)
    claim_storage_realm(engine, PERSONAL)
    with pytest.raises(StorageRealmMismatchError):
        claim_storage_realm(engine, ACME)


def test_direct_alembic_checks_the_realm_before_migrating(
    tmp_path: Path, make_catalog, monkeypatch
) -> None:
    database = tmp_path / "alembic.db"
    claim_storage_realm(engine_for(database), PERSONAL)
    organization = make_catalog(ORG_DIR, manifest=ORG_MANIFEST)
    monkeypatch.setenv("SDLC_MANAGER_CATALOG_PATHS", f'["{organization}"]')
    config = Config()
    config.set_main_option(SCRIPT_LOCATION, str(ROOT / MIGRATIONS_DIR))
    config.set_main_option("sqlalchemy.url", f"sqlite:///{database}")
    get_settings.cache_clear()
    try:
        with pytest.raises(StorageRealmMismatchError):
            command.upgrade(config, HEAD)
    finally:
        get_settings.cache_clear()
    with sqlite3.connect(database) as connection:
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master")}
    assert tables == {"TAMBITOALMACEN"}


def test_direct_alembic_uses_the_realm_database(tmp_path: Path, make_catalog, monkeypatch) -> None:
    organization = make_catalog(ORG_DIR, manifest=ORG_MANIFEST)
    monkeypatch.setenv("SDLC_MANAGER_CATALOG_PATHS", f'["{organization}"]')
    monkeypatch.setenv("SDLC_MANAGER_DATA_DIR", str(tmp_path / "data"))
    config = Config()
    config.set_main_option(SCRIPT_LOCATION, str(ROOT / MIGRATIONS_DIR))
    get_settings.cache_clear()
    try:
        command.upgrade(config, HEAD)
    finally:
        get_settings.cache_clear()
    assert stored(tmp_path / "data" / ACME / DB_FILE) == [ACME]


def test_run_migrations_without_url_targets_the_configured_realm(
    tmp_path: Path, make_catalog
) -> None:
    organization = make_catalog(ORG_DIR, manifest=ORG_MANIFEST)
    settings = Settings(_env_file=None, data_dir=tmp_path, catalog_paths=[str(organization)])
    run_migrations(settings)
    assert stored(tmp_path.resolve() / ACME / DB_FILE) == [ACME]


# Rutas del catalogo (D-40) --------------------------------------------------------------


def catalog_settings(project_root: Path) -> Settings:
    return Settings(_env_file=None, project_root=project_root)


@pytest.mark.parametrize(
    "value",
    [
        "relativa/catalogo",
        "builtin:../rules",
        "builtin:",
        "project:",
        "project:/etc",
        "project:../fuera",
    ],
)
def test_untrusted_catalog_references_are_rejected(tmp_path: Path, value: str) -> None:
    resolver = catalog_settings(tmp_path)
    with pytest.raises(CatalogPathError) as raised:
        resolver.resolve_catalog_path(value)
    assert raised.value.code is ErrorCode.CATALOG_INVALID


def test_project_reference_cannot_escape_through_symlinks(tmp_path: Path) -> None:
    project = tmp_path / "project"
    outside = tmp_path / "outside"
    project.mkdir()
    outside.mkdir()
    (project / "enlace").symlink_to(outside)
    resolver = catalog_settings(project)
    with pytest.raises(CatalogPathError):
        resolver.resolve_catalog_path("project:enlace")
    (project / "interno").mkdir()
    assert resolver.resolve_catalog_path("project:interno") == (project / "interno").resolve()


def test_absolute_home_and_builtin_references(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    resolver = catalog_settings(tmp_path)
    assert resolver.resolve_catalog_path("~/catalogo") == tmp_path / "catalogo"
    builtin = resolver.resolve_catalog_path("builtin:catalog-demo")
    assert builtin == resolver.resource_root / "knowledge" / "catalog-demo"
    assert resolver.resolved_catalog_paths(["builtin:catalog-demo"]) == [builtin]


def test_missing_configured_root_fails_without_fallback(tmp_path: Path) -> None:
    (tmp_path / "knowledge" / "catalog-demo").mkdir(parents=True)
    missing = tmp_path / "no-existe"
    loader = CatalogLoader(catalog_settings(tmp_path).resolved_catalog_paths([str(missing)]))
    with pytest.raises(CatalogLoadError) as raised:
        loader.load()
    assert [item.code for item in raised.value.errors] == ["ROOT_NOT_FOUND"]


def alembic_config(database: Path) -> Config:
    config = Config()
    config.set_main_option(SCRIPT_LOCATION, str(ROOT / MIGRATIONS_DIR))
    config.set_main_option("sqlalchemy.url", f"sqlite:///{database}")
    return config


def tables(database: Path) -> set[str]:
    with sqlite3.connect(database) as connection:
        return {row[0] for row in connection.execute("SELECT name FROM sqlite_master")}


def test_downgrade_keeps_the_realm_stamp(tmp_path: Path) -> None:
    database = tmp_path / "down.db"
    config = alembic_config(database)
    # Sin catalogo configurado, Alembic marca la base como sin-catalogo.
    command.upgrade(config, HEAD)
    command.downgrade(config, "0004_event_processor")
    assert "TAMBITOALMACEN" in tables(database)
    command.upgrade(config, HEAD)
    engine = engine_for(database)
    with pytest.raises(StorageRealmMismatchError):
        claim_storage_realm(engine, PERSONAL)
    assert stored(database) == [NO_CATALOG_IDENTITY]


def test_stamp_table_without_its_row_is_not_adopted(tmp_path: Path) -> None:
    database = tmp_path / "odd.db"
    engine = engine_for(database)
    claim_storage_realm(engine, PERSONAL)
    with sqlite3.connect(database) as connection:
        connection.execute("UPDATE TAMBITOALMACEN SET CAMBITO = 2")
    with pytest.raises(StorageRealmMismatchError) as raised:
        claim_storage_realm(engine, ACME)
    assert raised.value.code is ErrorCode.STORAGE_REALM_MISMATCH
    assert "Revise la base" in raised.value.message
    assert stored(database) == [PERSONAL]


def test_empty_stamp_table_is_rejected_without_writing(tmp_path: Path) -> None:
    database = tmp_path / "empty.db"
    engine = engine_for(database)
    claim_storage_realm(engine, PERSONAL)
    with sqlite3.connect(database) as connection:
        connection.execute("DELETE FROM TAMBITOALMACEN")
    before = database.read_bytes()
    with pytest.raises(StorageRealmUnclaimedError) as raised:
        claim_storage_realm(engine, PERSONAL)
    assert raised.value.code is ErrorCode.STORAGE_REALM_MISMATCH
    assert database.read_bytes() == before


def test_offline_alembic_is_refused_without_touching_the_database(tmp_path: Path) -> None:
    database = tmp_path / "offline.db"
    config = alembic_config(database)
    with pytest.raises(RuntimeError, match="offline"):
        command.upgrade(config, HEAD, sql=True)
    assert not database.exists()
