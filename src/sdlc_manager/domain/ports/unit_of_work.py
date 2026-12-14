"""Puerto de unidad de trabajo: un limite transaccional por caso de uso."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager
from typing import Protocol


class UnitOfWork(Protocol):
    """Equivalente a `@Transactional`: confirma al salir sin error y revierte si hay error.

    Las llamadas anidadas participan en la transaccion externa; solo la mas externa
    confirma o revierte. No expone tipos de persistencia.

    Ojo: una excepcion que el caso de uso interno captura y no propaga no revierte sus
    escrituras si ya hay una transaccion externa; solo la externa decide.
    """

    def transaction(self) -> AbstractContextManager[None]: ...


class NullUnitOfWork:
    """Sin limite transaccional: cada operacion de repositorio confirma por su cuenta."""

    @contextmanager
    def transaction(self) -> Iterator[None]:
        yield
