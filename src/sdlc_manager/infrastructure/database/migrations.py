from __future__ import annotations

from alembic import command
from alembic.config import Config

from ...config import Settings
from .db import ensure_sqlite_directory


def run_migrations(settings: Settings) -> None:
    """Aplica las migraciones empaquetadas con SDLC Manager.

    Usa siempre las migraciones propias (del wheel o del clon), nunca una carpeta
    `migrations/` del proyecto en el que trabaja el agente. No lee `alembic.ini`:
    en un wheel no existe y el logging ya lo configura el proceso.
    """
    ensure_sqlite_directory(settings.database_url)
    config = Config()
    config.set_main_option("script_location", _escape(str(settings.resource_root / "migrations")))
    config.set_main_option("sqlalchemy.url", _escape(settings.database_url))
    command.upgrade(config, "head")


def _escape(value: str) -> str:
    # Config usa interpolacion de configparser: un "%" literal debe ir duplicado.
    return value.replace("%", "%%")
