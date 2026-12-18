"""Argumentos y caso de uso de `sdlc-manager export` (SPEC-015, Requirement 5.4).

cli.py traduce los errores a JSON de D-10 y a los codigos de salida comunes.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, Final

from .config import get_settings
from .infrastructure.catalog.loader import CatalogLoader
from .infrastructure.export.model import (
    DEFAULT_HOOK_PHASE,
    ExportClient,
    ExportOptions,
    ExportTarget,
)
from .infrastructure.export.service import ExportRequest, ExportService

APPLY = "apply"
REMOVE = "remove"
STORE_TRUE = "store_true"

EXPORT_COMMANDS: Final = (
    ("plan", "Muestra el plan sin modificar archivos"),
    (APPLY, "Escribe los archivos administrados del cliente"),
    ("status", "Compara el destino con el catalogo por huella"),
    (REMOVE, "Retira solo lo exportado y restaura lo ajeno"),
)
DRY_RUN_COMMANDS: Final = frozenset({APPLY, REMOVE})


def add_export_parser(commands: Any) -> None:
    export = commands.add_parser(
        "export", help="Exporta el catalogo a archivos nativos de Kiro, Codex o Claude Code"
    )
    export_commands = export.add_subparsers(dest="export_command", required=True)
    for name, help_text in EXPORT_COMMANDS:
        command = export_commands.add_parser(name, help=help_text)
        command.add_argument("client", choices=[item.value for item in ExportClient])
        command.add_argument(
            "--target",
            choices=[item.value for item in ExportTarget],
            default=ExportTarget.WORKSPACE.value,
            help="global solo para Kiro (~/.kiro o KIRO_HOME)",
        )
        command.add_argument("--project-root", default=".")
        command.add_argument(
            "--catalog-path",
            action="append",
            default=[],
            help="Raiz del catalogo; reemplaza SDLC_MANAGER_CATALOG_PATHS (repetible)",
        )
        command.add_argument(
            "--cli-fallback",
            action=STORE_TRUE,
            help="Kiro: steerings fileMatch y auto como always (Kiro CLI V1/V2)",
        )
        command.add_argument(
            "--include-global-content",
            action=STORE_TRUE,
            help="Kiro workspace: incluye reglas de ambito y skills en el repo",
        )
        command.add_argument("--no-hooks", action=STORE_TRUE, help="No exporta el hook")
        command.add_argument(
            "--hook-phase", default=DEFAULT_HOOK_PHASE, help="Fase que pide el hook de contexto"
        )
        if name == APPLY:
            command.add_argument(
                "--confirm-realm", help="Confirma el ambito del primer apply global"
            )
        if name in DRY_RUN_COMMANDS:
            command.add_argument("--dry-run", action=STORE_TRUE, help="Igual que plan")


def execute_export(
    args: argparse.Namespace,
    environ: Mapping[str, str],
    home: Path,
    preview: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    project_root = Path(args.project_root).expanduser().absolute()
    # project: se resuelve contra el proyecto destino (D-40); el catalogo no sale del .env (D-43).
    settings = get_settings().model_copy(update={"project_root": project_root})
    catalog = CatalogLoader(settings.resolved_catalog_paths(args.catalog_path or None)).load()
    request = ExportRequest(
        client=ExportClient(args.client),
        target=ExportTarget(args.target),
        project_root=project_root,
        options=ExportOptions(
            include_global_content=args.include_global_content,
            cli_fallback=args.cli_fallback,
            hooks=not args.no_hooks,
            hook_phase=args.hook_phase,
        ),
        confirm_realm=getattr(args, "confirm_realm", None),
        dry_run=getattr(args, "dry_run", False),
    )
    service = ExportService(catalog, environ, home)
    if args.export_command == APPLY:
        return service.apply(request, preview)
    handlers = {
        "plan": service.plan,
        "status": service.status,
        REMOVE: service.remove,
    }
    return handlers[args.export_command](request)
