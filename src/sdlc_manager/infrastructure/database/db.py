from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from .models import Base

SQLITE_FILE_PREFIX = "sqlite:///"


def ensure_sqlite_directory(database_url: str) -> None:
    """Crea la carpeta de una base SQLite en archivo.

    Una carpeta nueva se crea con 0700 (solo el usuario); una existente no se modifica.
    """
    if not database_url.startswith(SQLITE_FILE_PREFIX):
        return
    raw_path = database_url.removeprefix(SQLITE_FILE_PREFIX).split("?", 1)[0]
    if raw_path in {":memory:", ""}:
        return
    Path(raw_path).parent.mkdir(mode=0o700, parents=True, exist_ok=True)


def create_database_engine(database_url: str) -> Engine:
    if database_url.startswith(SQLITE_FILE_PREFIX):
        ensure_sqlite_directory(database_url)
        engine = create_engine(
            database_url,
            connect_args={"check_same_thread": False},
            future=True,
            # Los errores de SQLAlchemy no deben incluir los valores del evento en el log.
            hide_parameters=True,
        )

        @event.listens_for(engine, "connect")
        def enable_foreign_keys(dbapi_connection: Any, _connection_record: Any) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

        return engine
    return create_engine(database_url, future=True, hide_parameters=True)


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def create_schema(engine: Engine) -> None:
    Base.metadata.create_all(engine)


# Sesion ambiente de la unidad de trabajo activa, junto con la fabrica que la creo.
# Solo la reutilizan los repositorios de esa misma fabrica (misma base de datos).
_ambient: ContextVar[tuple[sessionmaker[Session], Session] | None] = ContextVar(
    "sdlc_manager_ambient_session", default=None
)


def _ambient_session(factory: sessionmaker[Session]) -> Session | None:
    current = _ambient.get()
    if current is not None and current[0] is factory:
        return current[1]
    return None


@contextmanager
def session_scope(factory: sessionmaker[Session]) -> Iterator[Session]:
    ambient = _ambient_session(factory)
    if ambient is not None:
        # Dentro de una unidad de trabajo: flush para que las lecturas siguientes vean
        # lo escrito (autoflush=False); confirmar o revertir es tarea de la unidad.
        completed = False
        try:
            yield ambient
            completed = True
        finally:
            # Solo si el bloque termino bien: si fallo, la unidad de trabajo revierte.
            # En `finally` para que no dependa de como se reanude el generador.
            if completed:
                ambient.flush()
        return
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


class SqlAlchemyUnitOfWork:
    """Abre una sesion por caso de uso y la publica como sesion ambiente."""

    def __init__(self, factory: sessionmaker[Session]) -> None:
        self.factory = factory

    @contextmanager
    def transaction(self) -> Iterator[None]:
        if _ambient_session(self.factory) is not None:
            yield
            return
        session = self.factory()
        token = _ambient.set((self.factory, session))
        try:
            yield
            session.commit()
        except BaseException:
            session.rollback()
            raise
        finally:
            _ambient.reset(token)
            session.close()
