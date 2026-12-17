"""Estado privado del operador, separado de los archivos del repositorio (D-50)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from ...domain.errors import ErrorCode, SdlcError
from .model import ExportClient
from .primitives import UnsafePathError, atomic_write, confine, fingerprint, read_existing


class ExportReceipts:
    def __init__(self, home: Path, destination: Path) -> None:
        home = home.resolve()
        private = confine(home, ".sdlc-manager/export-receipts")
        if private.is_relative_to(destination) or destination.is_relative_to(private):
            raise UnsafePathError(".", "el destino se superpone con los recibos privados")
        self.directory = private / fingerprint(str(destination))

    def path(self, name: str) -> Path:
        return confine(self.directory, name)

    def read(self, name: str) -> str | None:
        return read_existing(self.path(name), name)

    def verify(self, client: ExportClient, manifest: str | None) -> None:
        expected = self.read(client.value)
        if expected != (fingerprint(manifest) if manifest is not None else None):
            raise SdlcError(
                ErrorCode.EXPORT_CONFLICT,
                "El manifiesto no coincide con el recibo privado; revisa las copias",
            )

    def remember(self, client: ExportClient, manifest: str | None) -> None:
        if manifest is None:
            self.path(client.value).unlink(missing_ok=True)
        else:
            atomic_write(self.path(client.value), fingerprint(manifest))

    @contextmanager
    def writing(self) -> Iterator[None]:
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        lock = self.path("writing")
        try:
            lock.mkdir(mode=0o700)
        except FileExistsError as error:
            raise SdlcError(
                ErrorCode.EXPORT_CONFLICT,
                "Escritura activa o interrumpida en el destino",
                retryable=True,
            ) from error
        try:
            yield
        finally:
            lock.rmdir()
