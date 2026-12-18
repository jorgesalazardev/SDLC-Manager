"""Compara un ExportPlan con el destino y lo aplica, informa o retira (SPEC-015).

- plan y status no escriben nada.
- apply es todo o nada frente a conflictos: archivo ajeno con el mismo nombre
  (UNMANAGED), parte administrada editada a mano (MODIFIED), marcadores rotos
  (INVALID_MANAGED) o AGENTS.md por encima del limite de Codex (TOO_LARGE).
- El manifiesto del destino guarda la huella de cada parte administrada; asi se
  detectan archivos desactualizados y ediciones manuales, y retirar solo toca lo
  propio. Tambien vincula el destino a un ambito: otro ambito es REALM_MISMATCH.
- Antes de modificar o retirar un archivo existente se copia a backups/.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ...domain.catalog import Realm
from ...domain.errors import ErrorCode, SdlcError
from .model import Action, ExportClient, ExportItem, ExportPlan, ExportTarget, FileMode, ItemKind
from .primitives import (
    FORMATS,
    MANAGED_MARKER,
    MAX_EXISTING_BYTES,
    RESERVED_PREFIX,
    ExportConflictError,
    ManagedContentError,
    UnsafePathError,
    atomic_write,
    backup,
    confine,
    fingerprint,
    read_existing,
    remove_empty_directory,
    safe_relative,
    unlink_file,
)
from .receipts import ExportReceipts

PLANNED = "planned"

STATE_DIR: Final = ".sdlc-manager/exports"
BACKUPS_DIR: Final = "backups"
NOT_VALIDATED: Final = "PENDIENTE: sin sesion real en el cliente (Requirement 4.3)"
UNMANAGED: Final = "UNMANAGED"
MODIFIED: Final = "MODIFIED"
INVALID_MANAGED: Final = "INVALID_MANAGED"
TOO_LARGE: Final = "TOO_LARGE"
SHA256: Final = r"^[0-9a-f]{64}$"
_STATES: Final = {Action.UNCHANGED: "in_sync", Action.REMOVE: "stale"}


@dataclass(frozen=True, slots=True)
class Destination:
    """Raiz ya resuelta del destino y etiqueta sin rutas absolutas (., ~/.kiro)."""

    root: Path
    label: str

    def display(self, relative: str) -> str:
        return f"{self.label}/{relative}"


class FileRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    # Huella de la parte administrada y del archivo completo tal como se escribio.
    fingerprint: str = Field(pattern=SHA256)
    written: str = Field(pattern=SHA256)
    mode: FileMode
    created: bool
    # Copia exacta del archivo previo a la primera exportacion (si existia).
    original_backup: str | None = None
    original_hash: str | None = None
    restore_exact: bool = True
    directories: tuple[str, ...] = ()
    kind: ItemKind = ItemKind.CONTEXT


class ExportManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    managed_by: Literal["sdlc-manager-managed"]
    client: ExportClient
    target: ExportTarget
    realm: str
    catalogs: tuple[str, ...]
    files: dict[str, FileRecord]


@dataclass(frozen=True, slots=True)
class _Entry:
    relative: str
    mode: FileMode
    action: Action
    existing: str | None
    item: ExportItem | None = None
    record: FileRecord | None = None
    reason: str | None = None
    # Contenido completo a escribir (create/update) y huella de la parte administrada.
    desired: str | None = None
    wanted: str = ""


class NativeExporter:
    """Aplica planes de un cliente sobre un destino vinculado a un ambito."""

    def __init__(
        self,
        destination: Destination,
        realm: Realm,
        catalogs: Iterable[str],
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        *,
        home: Path | None = None,
    ) -> None:
        self.destination = destination
        self.realm = realm
        self.catalogs = tuple(catalogs)
        self._clock = clock
        self.receipts = ExportReceipts(home or Path.home(), destination.root)

    @property
    def root(self) -> Path:
        return self.destination.root

    # Casos de uso ------------------------------------------------------------------

    def plan(self, plan: ExportPlan) -> dict[str, Any]:
        return self._report(PLANNED, plan, self._evaluate(plan))

    def status(self, plan: ExportPlan) -> dict[str, Any]:
        return self._report("status", plan, self._evaluate(plan), with_state=True)

    def apply(
        self,
        plan: ExportPlan,
        dry_run: bool = False,
        *,
        preview: Callable[[dict[str, Any]], None] | None = None,
        confirm_realm: str | None = None,
    ) -> dict[str, Any]:
        if dry_run:
            return self.plan(plan)
        with self.receipts.writing():
            entries = self._evaluate(plan)
            if preview:
                preview(self._report(PLANNED, plan, entries))
            _raise_conflicts(entries, self.destination)
            if plan.target is ExportTarget.GLOBAL and not self.receipts.read("realm"):
                if confirm_realm != self.realm.identity:
                    raise SdlcError(
                        ErrorCode.REALM_MISMATCH,
                        "El primer apply global requiere --confirm-realm " + self.realm.identity,
                    )
                atomic_write(self.receipts.path("realm"), self.realm.identity)
            backups = self._commit(plan.client, plan.target, entries)
            return self._report("applied", plan, entries, backups=backups)

    def remove(self, plan: ExportPlan, dry_run: bool = False) -> dict[str, Any]:
        if dry_run:
            return self._remove(plan, dry_run=True)
        with self.receipts.writing():
            return self._remove(plan, dry_run=False)

    def _remove(self, plan: ExportPlan, *, dry_run: bool) -> dict[str, Any]:
        manifest = self._load_manifest(plan)
        records = manifest.files if manifest else {}
        entries = [self._evaluate_stale(path, record) for path, record in sorted(records.items())]
        if manifest is None or dry_run:
            return self._report("not_exported" if manifest is None else PLANNED, plan, entries)
        _raise_conflicts(entries, self.destination)
        backups = self._commit(plan.client, plan.target, entries)
        return self._report("removed", plan, entries, backups=backups)

    # Evaluacion --------------------------------------------------------------------

    def _evaluate(self, plan: ExportPlan) -> list[_Entry]:
        _check_items(plan.items)
        manifest = self._load_manifest(plan)
        records = manifest.files if manifest else {}
        entries = [self._evaluate_item(item, records.get(item.path)) for item in plan.items]
        planned = {item.path for item in plan.items}
        entries += [
            self._evaluate_stale(path, record)
            for path, record in sorted(records.items())
            if path not in planned
        ]
        return entries

    def _evaluate_item(self, item: ExportItem, record: FileRecord | None) -> _Entry:
        existing = read_existing(confine(self.root, item.path), item.path)
        managed = FORMATS[item.mode]
        action, reason = _decide(managed.extract, existing, item.payload, record)
        desired = None
        if action in (Action.CREATE, Action.UPDATE):
            desired = managed.merge(existing, item.payload)
        # El limite vale para el archivo completo, tambien si la parte propia no cambia.
        final = desired if desired is not None else existing
        if item.mode is FileMode.FILE and desired is not None and MANAGED_MARKER not in desired:
            action, reason, desired = Action.CONFLICT, UNMANAGED, None
        limit = min(item.max_bytes or MAX_EXISTING_BYTES, MAX_EXISTING_BYTES)
        if final and len(final.encode("utf-8")) > limit:
            action, reason, desired = Action.CONFLICT, TOO_LARGE, None
        return _Entry(
            relative=item.path,
            mode=item.mode,
            action=action,
            existing=existing,
            item=item,
            record=record,
            reason=reason,
            desired=desired,
            wanted=fingerprint(item.payload),
        )

    def _evaluate_stale(self, relative: str, record: FileRecord) -> _Entry:
        existing = read_existing(confine(self.root, relative), relative)
        try:
            current = FORMATS[record.mode].extract(existing)
        except ManagedContentError:
            return _Entry(
                relative, record.mode, Action.CONFLICT, existing, None, record, INVALID_MANAGED
            )
        if current is not None and fingerprint(current) != record.fingerprint:
            return _Entry(relative, record.mode, Action.CONFLICT, existing, None, record, MODIFIED)
        if record.mode is FileMode.FILE and current is not None and MANAGED_MARKER not in current:
            # Un manifiesto no basta para retirar un archivo completo sin marcador propio.
            return _Entry(relative, record.mode, Action.CONFLICT, existing, None, record, UNMANAGED)
        return _Entry(relative, record.mode, Action.REMOVE, existing, None, record)

    # Escritura ---------------------------------------------------------------------

    def _commit(
        self, client: ExportClient, target: ExportTarget, entries: list[_Entry]
    ) -> list[str]:
        stamp = self._clock().strftime("%Y%m%dT%H%M%S%fZ")
        backup_relative = f"{STATE_DIR}/{BACKUPS_DIR}/{client.value}-{stamp}"
        backup_root = confine(self.root, backup_relative)
        files: dict[str, FileRecord] = {}
        backup_paths: list[str] = []
        # Preparar respaldos, retiros y manifiesto antes de la primera mutacion del destino.
        changes: list[tuple[str, str | None, str | None]] = []
        cleanup: set[str] = set()
        for entry in entries:
            path = confine(self.root, entry.relative)
            original = None
            if entry.existing is not None and (
                entry.record is None or entry.action in (Action.UPDATE, Action.REMOVE)
            ):
                original = f"{backup_relative}/{entry.relative}"
                backup_paths.append(entry.relative)
            if entry.action is Action.REMOVE:
                desired = self._withdraw(entry)
                if entry.record:
                    cleanup.update(entry.record.directories)
            else:
                desired = entry.desired if entry.desired is not None else entry.existing
                files[entry.relative] = self._record(entry, original, path)
            if desired != entry.existing:
                changes.append((entry.relative, entry.existing, desired))
        manifest = self._serialize(client, target, files)
        name = f"{STATE_DIR}/{client.value}.json"
        previous = read_existing(self._manifest_path(client), name)
        self.receipts.verify(client, previous)
        if previous != manifest:
            changes.append((name, previous, manifest))
        for relative in backup_paths:
            backup(confine(self.root, relative), backup_root, relative)
        with ExitStack() as rollback:
            for relative, before, after in changes:
                self._change(relative, before, after, rollback)
            if previous != manifest:
                self.receipts.remember(client, manifest)
            rollback.pop_all()
        for directory in sorted(cleanup, key=lambda value: -len(value)):
            folder = confine(self.root, directory)
            if folder.is_dir():
                remove_empty_directory(folder)
        return [
            self.destination.display(f"{backup_relative}/{relative}") for relative in backup_paths
        ]

    def _change(
        self, relative: str, before: str | None, after: str | None, rollback: ExitStack
    ) -> None:
        path = confine(self.root, relative)
        if read_existing(path, relative) != before:
            raise ExportConflictError([f"{relative} (MODIFIED)"])
        mode = path.stat().st_mode & 0o777 if before is not None else None
        if after is None:
            unlink_file(path)
        else:
            atomic_write(path, after)
        rollback.callback(self._restore, relative, before, after, mode)

    def _restore(
        self, relative: str, before: str | None, after: str | None, mode: int | None
    ) -> None:
        path = confine(self.root, relative)
        if read_existing(path, relative) != after:
            raise ExportConflictError(["Cambio concurrente; revisa las copias de seguridad"])
        if before is None:
            unlink_file(path)
        else:
            atomic_write(path, before, mode=mode)

    def _record(self, entry: _Entry, original: str | None, path: Path) -> FileRecord:
        assert entry.item is not None
        old = entry.record
        content = entry.desired if entry.desired is not None else entry.existing or ""
        directories = tuple(
            parent.relative_to(self.root).as_posix()
            for parent in path.parents
            if parent != self.root and parent.is_relative_to(self.root) and not parent.exists()
        )
        return FileRecord(
            fingerprint=entry.wanted,
            written=fingerprint(content),
            mode=entry.mode,
            created=old.created if old else entry.existing is None,
            original_backup=old.original_backup if old else original,
            original_hash=old.original_hash
            if old
            else fingerprint(entry.existing or "")
            if original
            else None,
            restore_exact=old is None
            or (
                old.restore_exact
                and entry.existing is not None
                and old.written == fingerprint(entry.existing)
            ),
            directories=old.directories if old else directories,
            kind=entry.item.kind,
        )

    def _withdraw(self, entry: _Entry) -> str | None:
        record = entry.record
        if entry.existing is None or record is None:
            return None
        if (
            record.original_backup
            and record.restore_exact
            and fingerprint(entry.existing) == record.written
        ):
            relative = record.original_backup
            original = read_existing(confine(self.root, relative), relative)
            if original is None or fingerprint(original) != record.original_hash:
                raise ExportConflictError([f"{entry.relative} (INVALID_BACKUP)"])
            return original
        if not record.created and entry.mode is FileMode.FILE:
            return entry.existing
        remaining = FORMATS[entry.mode].strip(entry.existing)
        return None if record.created and remaining == "" else remaining

    # Manifiesto y ambito -----------------------------------------------------------

    def _manifest_path(self, client: ExportClient) -> Path:
        return confine(self.root, f"{STATE_DIR}/{client.value}.json")

    def _read_manifest(self, client: ExportClient) -> ExportManifest | None:
        path = self._manifest_path(client)
        text = read_existing(path, f"{STATE_DIR}/{client.value}.json")
        self.receipts.verify(client, text)
        if text is None:
            return None
        try:
            return ExportManifest.model_validate_json(text)
        except ValidationError as error:
            raise SdlcError(
                ErrorCode.EXPORT_CONFLICT,
                f"El manifiesto de exportacion de {client.value} no es valido; no se toca "
                "ningun archivo",
            ) from error

    def _load_manifest(self, plan: ExportPlan) -> ExportManifest | None:
        """Manifiesto del cliente; antes comprueba que ningun cliente use otro ambito."""
        owner = self.receipts.read("realm")
        if owner is not None and owner != self.realm.identity:
            raise SdlcError(
                ErrorCode.REALM_MISMATCH,
                f"El destino pertenece a otro ambito; instancia {self.realm.identity}",
            )
        manifests = {item: self._read_manifest(item) for item in ExportClient}
        if any(
            manifest is not None and manifest.realm != self.realm.identity
            for manifest in manifests.values()
        ):
            raise SdlcError(
                ErrorCode.REALM_MISMATCH,
                f"El destino {self.destination.label} esta vinculado a otro ambito; la "
                f"instancia usa {self.realm.identity} y no mezcla catalogos (D-08)",
            )
        manifest = manifests[plan.client]
        if manifest is not None:
            _check_manifest(manifest, plan)
        return manifest

    def _serialize(
        self, client: ExportClient, target: ExportTarget, files: Mapping[str, FileRecord]
    ) -> str | None:
        if not files:
            return None
        manifest = ExportManifest(
            managed_by=MANAGED_MARKER,
            client=client,
            target=target,
            realm=self.realm.identity,
            catalogs=self.catalogs,
            files=dict(files),
        )
        text = manifest.model_dump_json(indent=2) + "\n"
        if len(text.encode()) > MAX_EXISTING_BYTES:
            raise ExportConflictError(["Manifiesto (TOO_LARGE)"])
        return text

    # Informe -----------------------------------------------------------------------

    def _report(
        self,
        status: str,
        plan: ExportPlan,
        entries: list[_Entry],
        *,
        backups: Iterable[str] = (),
        with_state: bool = False,
    ) -> dict[str, Any]:
        summary = Counter(entry.action.value for entry in entries)
        return {
            "status": status,
            "client": plan.client.value,
            "target": plan.target.value,
            "destination": self.destination.label,
            "realm": self.realm.identity,
            "catalogs": list(self.catalogs),
            "validation": NOT_VALIDATED,
            "files": [self._file_report(entry, with_state) for entry in entries],
            "summary": dict(sorted(summary.items())),
            "warnings": list(plan.warnings),
            "notes": list(plan.notes),
            "backups": list(backups),
        }

    def _file_report(self, entry: _Entry, with_state: bool) -> dict[str, Any]:
        data: dict[str, Any] = {
            "path": self.destination.display(entry.relative),
            "action": entry.action.value,
            "mode": entry.mode.value,
        }
        if entry.reason:
            data["reason"] = entry.reason
        if with_state:
            data["state"] = _state(entry)
        if entry.item is not None:
            data["kind"] = entry.item.kind.value
            data["support"] = entry.item.support.value
            data["sources"] = list(entry.item.sources)
            data["degradations"] = list(entry.item.degradations)
        elif entry.record is not None:
            data["kind"] = entry.record.kind.value
        return data


def _decide(
    extract: Callable[[str | None], str | None],
    existing: str | None,
    payload: str,
    record: FileRecord | None,
) -> tuple[Action, str | None]:
    try:
        current = extract(existing)
    except ManagedContentError:
        return Action.CONFLICT, INVALID_MANAGED
    if current is None:
        return (Action.CREATE if existing is None else Action.UPDATE), None
    if record is None:
        # Sin registro solo se adopta un contenido identico al exportado.
        return (Action.UNCHANGED, None) if current == payload else (Action.CONFLICT, UNMANAGED)
    if fingerprint(current) != record.fingerprint:
        return Action.CONFLICT, MODIFIED
    return (Action.UNCHANGED if current == payload else Action.UPDATE), None


def _state(entry: _Entry) -> str:
    if entry.reason:
        return entry.reason.lower()
    if entry.action in _STATES:
        return _STATES[entry.action]
    if entry.record is None:
        return "pending"
    return "missing" if entry.action is Action.CREATE else "outdated"


def _check_items(items: Iterable[ExportItem]) -> None:
    """Rutas unicas, fuera de la carpeta de estado y sin marcadores reservados."""
    seen: set[str] = set()
    for item in items:
        if safe_relative(item.path).parts[0] == ".sdlc-manager":
            raise UnsafePathError(item.path, "la carpeta de estado no se exporta")
        if item.path in seen:
            raise SdlcError(
                ErrorCode.CATALOG_INVALID,
                f"Dos piezas del catalogo se exportan a la misma ruta ({item.path})",
            )
        seen.add(item.path)
        if RESERVED_PREFIX in item.payload or "<!-- sdlc-manager:" in item.payload:
            raise SdlcError(
                ErrorCode.CATALOG_INVALID,
                f"{', '.join(item.sources)} contiene un marcador reservado de SDLC Manager",
            )


def _check_manifest(manifest: ExportManifest, plan: ExportPlan) -> None:
    """El manifiesto solo puede nombrar rutas que este cliente y destino exportan."""
    outside = [
        path
        for path in manifest.files
        if not any(
            path == item or (item.endswith("/") and path.startswith(item)) for item in plan.scope
        )
    ]
    if manifest.client is not plan.client or manifest.target is not plan.target or outside:
        raise SdlcError(
            ErrorCode.EXPORT_CONFLICT,
            f"El manifiesto de exportacion de {plan.client.value} nombra rutas o un destino que "
            "este cliente no exporta; no se toca ningun archivo",
        )


def _raise_conflicts(entries: Iterable[_Entry], destination: Destination) -> None:
    details = [
        f"{destination.display(entry.relative)} ({entry.reason})"
        for entry in entries
        if entry.action is Action.CONFLICT
    ]
    if details:
        raise ExportConflictError(details)
