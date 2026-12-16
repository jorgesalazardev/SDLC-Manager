from __future__ import annotations

from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from sdlc_manager.infrastructure.database.migrations import STORAGE_IDENTITY_ATTRIBUTE
from sdlc_manager.infrastructure.database.models import Base
from sdlc_manager.infrastructure.database.realm_guard import claim_storage_realm

config = context.config
if config.config_file_name is not None:
    # Sin esto se desactivan los loggers ya creados (p. ej. los de sdlc_manager y mcp).
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata
DATABASE_URL_OPTION = "sqlalchemy.url"

_identity = config.attributes.get(STORAGE_IDENTITY_ATTRIBUTE)
if _identity is None or not config.get_main_option(DATABASE_URL_OPTION):
    # Invocado con `uv run alembic` (modo desarrollo): misma base e identidad de ambito
    # que el servidor; tambien aqui se comprueba la marca antes de migrar (D-39).
    from sdlc_manager.config import get_settings
    from sdlc_manager.infrastructure.database.db import ensure_sqlite_directory
    from sdlc_manager.infrastructure.database.migrations import storage_target

    _database_url, _identity = storage_target(get_settings())
    if not config.get_main_option(DATABASE_URL_OPTION):
        ensure_sqlite_directory(_database_url)
        config.set_main_option(DATABASE_URL_OPTION, _database_url.replace("%", "%%"))


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    # Antes de cualquier migracion: otra identidad de ambito se rechaza sin escribir.
    claim_storage_realm(connectable, str(_identity))
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    # El modo offline genera SQL sin conectarse, asi que no puede comprobar la marca de
    # ambito (D-39); tampoco funciona con el modo batch de SQLite.
    raise RuntimeError("el modo offline de Alembic no esta soportado: use alembic upgrade en linea")
else:
    run_migrations_online()
