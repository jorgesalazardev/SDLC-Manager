"""Caso de uso de la exportacion nativa: arma el plan y elige el destino (SPEC-015).

Reglas de ambito (D-03, D-08, D-39 a D-43):
- Sin catalogo no hay exportacion (la identidad sin-catalogo nunca es personal).
- El destino workspace es la raiz del proyecto; si el proyecto esta vinculado a otro
  ambito en .sdlc-manager/config.json, REALM_MISMATCH. El perfil solo sale de esa
  vinculacion y del mismo ambito.
- El destino global solo existe para Kiro (~/.kiro o KIRO_HOME); Codex y Claude Code no
  escriben en alcance de usuario. La vinculacion del proyecto no cuenta para el destino
  global: lo protege su propio manifiesto (un ambito por maquina, D-49).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

from ...domain.catalog import Catalog, Realm, StackProfile
from ...domain.errors import ErrorCode, SdlcError
from ..catalog.binding import bound_profile, bound_realm
from .claude import plan_claude
from .codex import plan_codex
from .exporter import Destination, NativeExporter
from .kiro import plan_kiro
from .model import ExportClient, ExportOptions, ExportPlan, ExportSource, ExportTarget
from .receipts import ExportReceipts

Planner = Callable[[ExportSource, ExportTarget], ExportPlan]
PLANNERS: Final[Mapping[ExportClient, Planner]] = {
    ExportClient.KIRO: plan_kiro,
    ExportClient.CODEX: plan_codex,
    ExportClient.CLAUDE_CODE: plan_claude,
}
KIRO_HOME_ENV: Final = "KIRO_HOME"


@dataclass(frozen=True, slots=True)
class ExportRequest:
    client: ExportClient
    target: ExportTarget
    project_root: Path
    options: ExportOptions = field(default_factory=ExportOptions)
    dry_run: bool = False
    confirm_realm: str | None = None


class ExportService:
    def __init__(self, catalog: Catalog, environ: Mapping[str, str], home: Path) -> None:
        self._catalog = catalog
        self._environ = environ
        self._home = home

    def plan(self, request: ExportRequest) -> dict[str, Any]:
        exporter, plan = self._prepare(request)
        return exporter.plan(plan)

    def status(self, request: ExportRequest) -> dict[str, Any]:
        exporter, plan = self._prepare(request)
        return exporter.status(plan)

    def apply(
        self, request: ExportRequest, preview: Callable[[dict[str, Any]], None] | None = None
    ) -> dict[str, Any]:
        exporter, plan = self._prepare(request)
        return exporter.apply(
            plan, dry_run=request.dry_run, preview=preview, confirm_realm=request.confirm_realm
        )

    def remove(self, request: ExportRequest) -> dict[str, Any]:
        exporter, plan = self._prepare(request)
        return exporter.remove(plan, dry_run=request.dry_run)

    def _prepare(self, request: ExportRequest) -> tuple[NativeExporter, ExportPlan]:
        realm = self._catalog.realm
        if realm is None:
            raise SdlcError(
                ErrorCode.CATALOG_NOT_FOUND,
                "La exportacion requiere un catalogo (SDLC_MANAGER_CATALOG_PATHS o --catalog-path)",
            )
        destination, profile = self._destination(request, realm)
        source = ExportSource(self._catalog, realm, profile, request.options)
        exporter = NativeExporter(destination, realm, self._catalog.catalog_ids, home=self._home)
        return exporter, PLANNERS[request.client](source, request.target)

    def _destination(
        self, request: ExportRequest, realm: Realm
    ) -> tuple[Destination, StackProfile | None]:
        root = request.project_root.expanduser().resolve()
        if not root.is_dir():
            raise SdlcError(
                ErrorCode.INVALID_ARGUMENT, "--project-root debe ser un directorio sin enlaces"
            )
        if bound_realm(root) not in (None, realm):
            raise SdlcError(ErrorCode.REALM_MISMATCH, "El proyecto pertenece a otro ambito")
        if request.confirm_realm is not None and request.confirm_realm != realm.identity:
            raise SdlcError(
                ErrorCode.REALM_MISMATCH, "El ambito confirmado no coincide con el catalogo"
            )
        if request.options.include_global_content and (
            request.client is not ExportClient.KIRO or request.target is not ExportTarget.WORKSPACE
        ):
            raise SdlcError(
                ErrorCode.INVALID_ARGUMENT, "--include-global-content requiere Kiro workspace"
            )
        if request.client is ExportClient.KIRO:
            kiro = self._kiro_global()
            receipts = ExportReceipts(self._home, kiro.root)
            if request.options.include_global_content and receipts.read(ExportClient.KIRO.value):
                raise SdlcError(
                    ErrorCode.EXPORT_CONFLICT, "Ya existe una exportacion global de Kiro"
                )
            owner = receipts.read("realm")
            if owner not in (None, realm.identity):
                raise SdlcError(
                    ErrorCode.REALM_MISMATCH,
                    f"El home pertenece a otro ambito; instancia {realm.identity}",
                )
            if request.target is ExportTarget.GLOBAL:
                return kiro, None
        elif request.target is ExportTarget.GLOBAL:
            raise SdlcError(ErrorCode.INVALID_ARGUMENT, "Solo Kiro admite --target global")
        return Destination(root, "."), bound_profile(root, self._catalog)

    def _kiro_global(self) -> Destination:
        configured = self._environ.get(KIRO_HOME_ENV, "").strip()
        path = Path(configured).expanduser() if configured else self._home / ".kiro"
        if not path.is_absolute():
            raise SdlcError(ErrorCode.INVALID_ARGUMENT, "KIRO_HOME debe ser una ruta absoluta")
        path = path.resolve()
        return Destination(path, "$KIRO_HOME" if configured else "~/.kiro")
