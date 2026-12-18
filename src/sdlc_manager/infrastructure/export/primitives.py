"""Primitivas seguras de escritura para la exportacion nativa (SPEC-015, tarea 1).

Mismos principios que IntegrationInstaller (backup, escritura atomica, marcador y retiro
selectivo), en un modulo sin estado y sin rutas absolutas en los mensajes:

- confine(): toda ruta es relativa a la raiz del destino, normalizada, sin "..", y
  ningun componente existente puede ser un enlace simbolico.
- atomic_write(): archivo temporal en la misma carpeta, fsync y os.replace.
- Formatos administrados: archivo completo, bloque delimitado en Markdown y entradas
  marcadas dentro de un JSON de hooks. Cada uno sabe extraer, fusionar y retirar solo
  su parte, sin tocar el contenido ajeno.
"""

from __future__ import annotations

import errno
import hashlib
import json
import os
import re
import secrets
import stat
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path, PurePosixPath
from typing import Any, Final, Protocol

from ...domain.errors import ErrorCode, SdlcError
from .model import FileMode

ENCODING = "utf-8"

MANAGED_MARKER: Final = "sdlc-manager-managed"
BLOCK_START: Final = "<!-- sdlc-manager-export:start -->"
BLOCK_END: Final = "<!-- sdlc-manager-export:end -->"
# Ningun contenido exportado puede traer un marcador de bloque: romperia el retiro.
RESERVED_PREFIX: Final = "<!-- sdlc-manager-export:"
HOOK_MARKER: Final = "sdlc-manager-managed:export"
HOOK_LABEL: Final = f"SDLC Manager: contexto ({HOOK_MARKER})"
HOOKS_KEY: Final = "hooks"
MAX_EXISTING_BYTES: Final = 1024 * 1024
_SEGMENT = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
_MAX_LISTED: Final = 10


class UnsafePathError(SdlcError):
    """La ruta saldria del destino o atraviesa un enlace simbolico."""

    def __init__(self, relative: str, reason: str) -> None:
        super().__init__(ErrorCode.UNSAFE_PATH, f"Ruta de exportacion no permitida: {reason}")


class ExportConflictError(SdlcError):
    """Hay archivos ajenos, editados a mano o ilegibles: no se escribe nada."""

    def __init__(self, details: list[str]) -> None:
        listed = ", ".join(details[:_MAX_LISTED])
        more = f" y {len(details) - _MAX_LISTED} mas" if len(details) > _MAX_LISTED else ""
        super().__init__(
            ErrorCode.EXPORT_CONFLICT,
            f"{len(details)} conflicto(s) de exportacion: {listed}{more}. "
            "No se modifico ningun archivo; revisa export plan",
        )
        self.details = details


class ManagedContentError(Exception):
    """La parte administrada de un archivo esta incompleta o no se puede leer."""


def fingerprint(text: str) -> str:
    return hashlib.sha256(text.encode(ENCODING)).hexdigest()


def safe_relative(relative: str) -> PurePosixPath:
    """Valida una ruta relativa POSIX normalizada con segmentos simples."""
    path = PurePosixPath(relative)
    if path.is_absolute() or not path.parts or path.as_posix() != relative:
        raise UnsafePathError(relative, "debe ser una ruta relativa normalizada")
    if any(part == ".." or not _SEGMENT.fullmatch(part) for part in path.parts):
        raise UnsafePathError(relative, "contiene segmentos no permitidos")
    return path


def confine(root: Path, relative: str) -> Path:
    """Ruta dentro de root (ya resuelta); rechaza cualquier enlace simbolico en el camino."""
    if root.is_symlink() or root.resolve() != root.absolute():
        raise UnsafePathError(".", "la raiz no puede atravesar un enlace simbolico")
    current = root
    for part in safe_relative(relative).parts:
        current = current / part
        if current.is_symlink():
            raise UnsafePathError(relative, "un enlace simbolico no se sigue")
    return current


@contextmanager
def _parent_handle(path: Path, *, create: bool = False) -> Iterator[tuple[str, int | None]]:
    """En POSIX cada operacion queda anclada al directorio abierto sin seguir enlaces."""
    parent = path.absolute().parent
    if os.name != "posix":
        if parent.resolve() != parent or path.is_symlink() or path.is_junction():
            raise UnsafePathError(".", "enlace en el destino")
        if create:
            parent.mkdir(parents=True, exist_ok=True)
        yield str(path), None
        return
    flags = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY
    fd = os.open(parent.anchor, flags)
    try:
        for part in parent.parts[1:]:
            if create:
                try:
                    os.mkdir(part, mode=0o700, dir_fd=fd)
                except FileExistsError:
                    pass
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        yield path.name, fd
    finally:
        os.close(fd)


def _open_at(name: str, flags: int, parent: int | None, mode: int = 0o600) -> int:
    return (
        os.open(name, flags, mode) if parent is None else os.open(name, flags, mode, dir_fd=parent)
    )


def _stat_at(name: str, parent: int | None) -> os.stat_result:
    return os.stat(name) if parent is None else os.stat(name, dir_fd=parent, follow_symlinks=False)


def _unlink_at(name: str, parent: int | None) -> None:
    os.unlink(name) if parent is None else os.unlink(name, dir_fd=parent)


def read_existing(path: Path, relative: str) -> str | None:
    try:
        with _parent_handle(path) as (name, parent):
            flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
            fd = _open_at(name, flags | getattr(os, "O_BINARY", 0), parent)
            try:
                if not stat.S_ISREG(os.fstat(fd).st_mode):
                    raise UnsafePathError(relative, "no es un archivo regular")
                with os.fdopen(fd, "rb", closefd=False) as handle:
                    data = handle.read(MAX_EXISTING_BYTES + 1)
            finally:
                os.close(fd)
    except FileNotFoundError:
        return None
    if len(data) > MAX_EXISTING_BYTES:
        raise ExportConflictError([f"{relative} (TOO_LARGE)"])
    try:
        return data.decode(ENCODING)
    except UnicodeDecodeError as error:
        raise ExportConflictError([f"{relative} (INVALID_ENCODING)"]) from error


def _write_new(name: str, parent: int | None, content: str, mode: int) -> None:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    with os.fdopen(_open_at(name, flags, parent, 0o600), "wb") as handle:
        handle.write(content.encode(ENCODING))
        handle.flush()
        if os.name == "posix":
            os.fchmod(handle.fileno(), mode & 0o777)
        os.fsync(handle.fileno())


def atomic_write(path: Path, content: str, *, mode: int | None = None) -> None:
    """Reemplaza un archivo regular y conserva sus permisos; archivo nuevo es privado."""
    with _parent_handle(path, create=True) as (name, parent):
        try:
            existing = _stat_at(name, parent)
            if not stat.S_ISREG(existing.st_mode):
                raise UnsafePathError(".", "no es un archivo regular")
            if mode is None:
                mode = stat.S_IMODE(existing.st_mode)
        except FileNotFoundError:
            pass
        temp = str(Path(name).with_name(".sdlc-export-" + secrets.token_hex(16) + ".tmp"))
        try:
            _write_new(temp, parent, content, mode if mode is not None else 0o600)
            os.replace(temp, name) if parent is None else os.replace(
                temp, name, src_dir_fd=parent, dst_dir_fd=parent
            )
        except FileExistsError:
            raise
        except BaseException:
            try:
                _unlink_at(temp, parent)
            except FileNotFoundError:
                pass
            raise


def unlink_file(path: Path) -> None:
    with _parent_handle(path) as (name, parent):
        _unlink_at(name, parent)


def remove_empty_directory(path: Path) -> None:
    with _parent_handle(path) as (name, parent):
        try:
            os.rmdir(name) if parent is None else os.rmdir(name, dir_fd=parent)
        except OSError as error:
            if error.errno not in (errno.ENOTEMPTY, errno.EEXIST, errno.ENOENT):
                raise


def backup(path: Path, backup_root: Path, relative: str) -> None:
    target = confine(backup_root, relative)
    content = read_existing(path, relative)
    if content is None:
        raise ExportConflictError(["El archivo cambio durante la exportacion"])
    with _parent_handle(target, create=True) as (name, parent):
        _write_new(name, parent, content, 0o600)


def prune_empty_parents(path: Path, root: Path) -> None:
    """Retira carpetas vacias desde path.parent hasta root (sin incluirla)."""
    current = path.parent
    while current != root and current.is_relative_to(root) and not any(current.iterdir()):
        current.rmdir()
        current = current.parent


# Formatos administrados ----------------------------------------------------------------


class ManagedFormat(Protocol):
    def extract(self, existing: str | None) -> str | None:
        """Parte administrada actual; None si el archivo no la tiene."""

    def merge(self, existing: str | None, payload: str) -> str:
        """Contenido completo del archivo con la parte administrada nueva."""

    def strip(self, existing: str) -> str:
        """Contenido sin la parte administrada; "" si no queda nada."""


class WholeFile:
    """El archivo completo es administrado (steerings, skills, hooks de Kiro)."""

    def extract(self, existing: str | None) -> str | None:
        return existing

    def merge(self, existing: str | None, payload: str) -> str:
        return payload

    def strip(self, existing: str) -> str:
        return ""


class MarkdownBlock:
    """Bloque delimitado dentro de AGENTS.md o CLAUDE.md; el resto no se toca."""

    def extract(self, existing: str | None) -> str | None:
        text = existing or ""
        if BLOCK_START not in text and BLOCK_END not in text:
            return None
        if (
            text.count(BLOCK_START) != 1
            or text.count(BLOCK_END) != 1
            or text.index(BLOCK_START) > text.index(BLOCK_END)
        ):
            raise ManagedContentError("marcadores de bloque incompletos o repetidos")
        inner = text.split(BLOCK_START, 1)[1].split(BLOCK_END, 1)[0]
        return inner.strip("\n")

    def merge(self, existing: str | None, payload: str) -> str:
        text = existing or ""
        block = f"{BLOCK_START}\n{payload}\n{BLOCK_END}"
        if self.extract(text) is None:
            return f"{text}\n{block}\n" if text else f"{block}\n"
        before, rest = text.split(BLOCK_START, 1)
        return before + block + rest.split(BLOCK_END, 1)[1]

    def strip(self, existing: str) -> str:
        if self.extract(existing) is None:
            return existing
        before, rest = existing.split(BLOCK_START, 1)
        # Solo se retiran los dos separadores que agrega merge; los demas bytes son ajenos.
        return before.removesuffix("\n") + rest.split(BLOCK_END, 1)[1].removeprefix("\n")


class HooksJson:
    """Entradas marcadas con HOOK_MARKER dentro de un JSON {"hooks": {evento: [...]}}."""

    def extract(self, existing: str | None) -> str | None:
        ours, _ = _split_hooks(_load_hooks_document(existing))
        return canonical_hooks(ours) if ours else None

    def merge(self, existing: str | None, payload: str) -> str:
        document = _load_hooks_document(existing)
        _, theirs = _split_hooks(document)
        for event, entries in json.loads(payload).items():
            theirs.setdefault(event, []).extend(entries)
        document[HOOKS_KEY] = theirs
        return _dump_document(document)

    def strip(self, existing: str) -> str:
        document = _load_hooks_document(existing)
        _, theirs = _split_hooks(document)
        if theirs:
            document[HOOKS_KEY] = theirs
        else:
            document.pop(HOOKS_KEY, None)
        return _dump_document(document) if document else ""


FORMATS: Final[Mapping[FileMode, ManagedFormat]] = {
    FileMode.FILE: WholeFile(),
    FileMode.BLOCK: MarkdownBlock(),
    FileMode.JSON_HOOKS: HooksJson(),
}


def canonical_hooks(hooks: Mapping[str, list[Any]]) -> str:
    return json.dumps(hooks, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _dump_document(document: dict[str, Any]) -> str:
    return json.dumps(document, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def _load_hooks_document(text: str | None) -> dict[str, Any]:
    if text is None or not text.strip():
        return {}
    try:
        document = json.loads(text)
    except json.JSONDecodeError as error:
        raise ManagedContentError("el archivo de hooks no es JSON valido") from error
    if not isinstance(document, dict) or not isinstance(document.get(HOOKS_KEY, {}), dict):
        raise ManagedContentError('el archivo de hooks debe ser {"hooks": {...}}')
    return document


def _is_managed(entry: object) -> bool:
    if not isinstance(entry, dict) or not isinstance(entry.get(HOOKS_KEY), list):
        return False
    handlers = entry[HOOKS_KEY]
    owned = [h for h in handlers if isinstance(h, dict) and h.get("statusMessage") == HOOK_LABEL]
    if owned and (len(handlers) != 1 or set(entry) != {HOOKS_KEY}):
        raise ManagedContentError("grupo de hooks con propiedad ambigua")
    return bool(owned)


def _split_hooks(document: dict[str, Any]) -> tuple[dict[str, list[Any]], dict[str, list[Any]]]:
    """Separa las entradas propias (marcadas) de las ajenas, por evento."""
    ours: dict[str, list[Any]] = {}
    theirs: dict[str, list[Any]] = {}
    for event, entries in document.get(HOOKS_KEY, {}).items():
        if not isinstance(entries, list):
            raise ManagedContentError("cada evento de hooks debe ser una lista")
        mine = [entry for entry in entries if _is_managed(entry)]
        rest = [entry for entry in entries if not _is_managed(entry)]
        if mine:
            ours[event] = mine
        if rest or not mine:
            theirs[event] = rest
    return ours, theirs
