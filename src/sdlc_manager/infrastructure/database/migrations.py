from __future__ import annotations

from alembic import command
from alembic.config import Config

from ...config import Settings
from ...domain.catalog import storage_identity
from ..catalog.loader import CatalogLoader
from .db import ensure_sqlite_directory

# Identidad de ambito que env.py comprueba antes de migrar (D-39).
STORAGE_IDENTITY_ATTRIBUTE = "sdlc_storage_identity"


def storage_target(settings: Settings) -> tuple[str, str]:
    """URL e identidad de la base del ambito configurado; solo lee los manifiestos."""
    realm = CatalogLoader(settings.resolved_catalog_paths()).load_realm()
    return settings.database_url_for(realm), storage_identity(realm)


def run_migrations(
    settings: Settings, database_url: str | None = None, identity: str | None = None
) -> None:
    """Aplica las migraciones empaquetadas con SDLC Manager.

    Usa siempre las migraciones propias (del wheel o del clon), nunca una carpeta
    `migrations/` del proyecto en el que trabaja el agente. No lee `alembic.ini`:
    en un wheel no existe y el logging ya lo configura el proceso.
    """
    if database_url is None or identity is None:
        database_url, identity = storage_target(settings)
    ensure_sqlite_directory(database_url)
    config = Config()
    config.set_main_option("script_location", _escape(str(settings.resource_root / "migrations")))
    config.set_main_option("sqlalchemy.url", _escape(database_url))
    config.attributes[STORAGE_IDENTITY_ATTRIBUTE] = identity
    command.upgrade(config, "head")


def _escape(value: str) -> str:
    # Config usa interpolacion de configparser: un "%" literal debe ir duplicado.
    return value.replace("%", "%%")
