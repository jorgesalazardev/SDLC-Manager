"""Marca de ambito de la base de datos (SPEC-013, D-39 y D-42).

Cada base guarda la identidad del ambito que la creo o la adopto: personal,
organization/<id> o sin-catalogo. Abrirla con otra identidad se rechaza antes de
migrar o escribir; nunca se reasigna. Una base sin marca (anterior a la marca) la
adopta, de forma atomica, la primera identidad que la abre.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import cast

from sqlalchemy import Connection, Engine, Table, inspect, select
from sqlalchemy.exc import IntegrityError

from ...domain.errors import ErrorCode, SdlcError
from .models import StorageRealmRecord

logger = logging.getLogger(__name__)

_STAMP_ROW_ID = 1
_TABLE = cast(Table, StorageRealmRecord.__table__)


class StorageRealmMismatchError(SdlcError):
    def __init__(self, stored: str, expected: str) -> None:
        super().__init__(
            ErrorCode.STORAGE_REALM_MISMATCH,
            f"La base de datos pertenece al ambito {stored} y esta ejecucion es del ambito "
            f"{expected}; no se reasigna. Usa la base de ese ambito u otra base vacia.",
        )
        self.stored = stored
        self.expected = expected


class StorageRealmUnclaimedError(StorageRealmMismatchError):
    def __init__(self) -> None:
        SdlcError.__init__(
            self,
            ErrorCode.STORAGE_REALM_MISMATCH,
            "La base de datos tiene la tabla de marca de ambito sin una marca valida; no se "
            "adopta. Revise la base antes de volver a abrirla.",
        )


def claim_storage_realm(engine: Engine, identity: str) -> None:
    """Comprueba la marca de ambito y, si no existe, la escribe de forma atomica.

    En SQLite usa BEGIN IMMEDIATE: dos procesos que compiten se serializan y el
    perdedor ve la marca del ganador, falla y no modifica nada. En otros motores la
    clave primaria fija de la marca impide dos adopciones.
    """
    if engine.dialect.name == "sqlite":
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
            connection.exec_driver_sql("BEGIN IMMEDIATE")
            try:
                _claim(connection, identity)
            except BaseException:
                connection.exec_driver_sql("ROLLBACK")
                raise
            connection.exec_driver_sql("COMMIT")
        return
    try:
        with engine.begin() as connection:
            _claim(connection, identity)
    except IntegrityError:
        # Otro proceso adopto la base entre la lectura y la escritura: se relee.
        with engine.connect() as connection:
            _check(_stored_identity(connection), identity)


def _claim(connection: Connection, identity: str) -> None:
    inspector = inspect(connection)
    table = _TABLE
    if inspector.has_table(table.name):
        stored = _stored_identity(connection)
        if stored is not None:
            _check(stored, identity)
            return
        # La tabla existe pero no tiene una marca valida (vacia o sin la fila 1): puede ser
        # una restauracion incompleta. No se adopta; se pide revision.
        raise StorageRealmUnclaimedError()
    legacy = bool(set(inspector.get_table_names()) - {table.name})
    table.create(connection, checkfirst=True)
    connection.execute(
        table.insert().values(CAMBITO=_STAMP_ROW_ID, IDENTIDAD=identity, FRECLAMO=datetime.now(UTC))
    )
    if legacy:
        # Base con datos anteriores a la marca: la adopta este ambito y queda avisado.
        logger.warning("La base de datos no tenia marca de ambito; queda adoptada por %s", identity)


def _stored_identity(connection: Connection) -> str | None:
    table = _TABLE
    return connection.execute(
        select(table.c.IDENTIDAD).where(table.c.CAMBITO == _STAMP_ROW_ID)
    ).scalar_one_or_none()


def _check(stored: str | None, identity: str) -> None:
    if stored != identity:
        raise StorageRealmMismatchError(str(stored), identity)
