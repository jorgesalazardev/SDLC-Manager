from __future__ import annotations

import argparse
import importlib.util
import json
import os
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from enum import IntEnum
from pathlib import Path
from typing import Any, BinaryIO, Never, TextIO, cast

from pydantic import ValidationError
from pydantic_settings import SettingsError

from .application.event_schemas import EventProcessingResult
from .application.services.task_context_hook import HOOK_BUDGET, render_hook
from .application.task_context_schemas import DEFAULT_MAX_CHARS, TaskContextInput
from .cli_export import add_export_parser, execute_export
from .config import get_settings
from .domain.enums import EvaluationResult, EventProcessingStatus
from .domain.errors import ErrorCode, SdlcError
from .infrastructure.catalog.binding import bind_profile
from .infrastructure.catalog.loader import CatalogLoader, CatalogLoadError
from .infrastructure.container import build_container
from .infrastructure.integrations.installer import IntegrationError, IntegrationInstaller
from .mcp.errors import error_json, validation_error_message

MAX_STDIN_BYTES = 1024 * 1024
HOOK_FORMAT = "hook"
APPEND = "append"


class CliExitCode(IntEnum):
    INFO = 0
    PASS = 10
    WARN = 20
    BLOCK = 30
    REJECTED = 40
    ERROR_FATAL = 50
    ERROR_RETRYABLE = 51


def run_cli(
    argv: Sequence[str],
    stdin: BinaryIO,
    stdout: TextIO,
    stderr: TextIO,
) -> int:
    try:
        args = _build_parser(export_mode=bool(argv and argv[0] == "export")).parse_args(list(argv))
    except _ExportArgumentError:
        return _context_error(
            ErrorCode.INVALID_ARGUMENT,
            "Argumentos de exportacion invalidos; consulta export --help",
            stdout,
            CliExitCode.REJECTED,
        )
    if args.command == "init":
        args.integration_command = "install"
        return _run_integrations(args, stdout, stderr)
    if args.command == "integrations":
        return _run_integrations(args, stdout, stderr)
    if args.command == "hook":
        return _run_hook(args)
    if args.command == "catalog":
        return _run_catalog(args, stdout, stderr)
    if args.command == "context":
        return _run_context(args, stdout, stderr)
    if args.command == "export":
        return _run_export(args, stdout, stderr)
    if not args.stdin:
        return _write_result(
            _result(
                EventProcessingStatus.REJECTED,
                "El modo de entrada debe ser stdin",
                "INVALID_ARGUMENTS",
            ),
            stdout,
        )

    payload, input_error = _read_payload(stdin)
    if input_error is not None:
        return _write_result(input_error, stdout)

    try:
        settings = get_settings()
        # Catalogo y marca de ambito antes de migrar o escribir (D-39).
        container = build_container(
            settings, initialize_schema=False, migrate=settings.auto_migrate
        )
        result = container.event_processor.process_payload(payload)
    except SdlcError as error:
        # Rechazo esperado (p. ej. STORAGE_REALM_MISMATCH): codigo estable, sin traza.
        stderr.write(f"sdlc-manager: almacenamiento rechazado: {error.message}\n")
        result = _result(EventProcessingStatus.ERROR, error.message, error.code.value)
    except Exception:
        stderr.write("sdlc-manager: no fue posible inicializar el almacenamiento local\n")
        result = _result(
            EventProcessingStatus.ERROR,
            "No fue posible inicializar el almacenamiento local",
            "CLI_BOOTSTRAP_ERROR",
        )
    return _write_result(result, stdout)


def _run_integrations(args: argparse.Namespace, stdout: TextIO, stderr: TextIO) -> int:
    try:
        settings = get_settings()
        project_root = (
            Path(args.project_root).expanduser().resolve()
            if args.project_root
            else settings.project_root
        )
        installer = IntegrationInstaller(project_root, scope=args.scope)
        providers = list(args.providers)
        if args.integration_command in {"list", "status"}:
            result = installer.list_status()
            if providers:
                result["providers"] = [
                    item for item in result["providers"] if item["provider"] in providers
                ]
        elif args.integration_command == "plan":
            result = installer.plan(providers)
        elif args.integration_command == "install":
            result = installer.install(
                providers,
                project_id=args.project_id,
                require_project_id=args.command == "init",
            )
        else:
            result = installer.uninstall(providers)
        if result.get("status") == "partial":
            return _write_integration_result(result, stdout, 40)
        return _write_integration_result(result, stdout, 0)
    except (IntegrationError, OSError, ValueError) as error:
        stderr.write(f"sdlc-manager: integracion rechazada: {error}\n")
        result = {
            "status": "rejected",
            "error_code": "INTEGRATION_REJECTED",
            "explanation": str(error),
        }
        return _write_integration_result(result, stdout, 40)


def _run_catalog(args: argparse.Namespace, stdout: TextIO, stderr: TextIO) -> int:
    settings = get_settings()
    project_root = (
        Path(args.project_root).expanduser().resolve()
        if args.catalog_command == "bind"
        else settings.project_root
    )
    # project: se resuelve contra el proyecto destino, el mismo donde se guarda (D-40).
    settings = settings.model_copy(update={"project_root": project_root})
    try:
        # Mismas reglas que SDLC_MANAGER_CATALOG_PATHS: absolutas, builtin: o project:.
        paths = settings.resolved_catalog_paths(args.catalog_path or None)
        catalog = CatalogLoader(paths).load()
        if args.catalog_command == "bind":
            binding = bind_profile(project_root, catalog, args.profile)
            result = _catalog_result("bound", binding=binding)
        else:
            result = _catalog_result(
                "valid",
                realm=catalog.realm.model_dump(mode="json") if catalog.realm else None,
                catalogs=list(catalog.catalog_ids),
                profiles=len(catalog.profiles),
                steerings=len(catalog.steerings),
                skills=len(catalog.skills),
                skills_without_status=sum(
                    1 for item in catalog.skills.values() if item.status is None
                ),
            )
    except OSError:
        # Sin la ruta ni la traza: solo un mensaje estable.
        stderr.write("sdlc-manager: catalogo rechazado: error de sistema de archivos\n")
        result = _catalog_result(
            "rejected", error_code="CATALOG_IO_ERROR", explanation="Error de sistema de archivos"
        )
        return _write_integration_result(result, stdout, int(CliExitCode.REJECTED))
    except SdlcError as error:
        stderr.write(f"sdlc-manager: catalogo rechazado: {error.message}\n")
        result = _catalog_result("rejected", error_code=error.code.value, explanation=error.message)
        if isinstance(error, CatalogLoadError):
            result["errors"] = [item.as_dict() for item in error.errors]
        return _write_integration_result(result, stdout, int(CliExitCode.REJECTED))
    return _write_integration_result(result, stdout, int(CliExitCode.INFO))


def _run_context(args: argparse.Namespace, stdout: TextIO, stderr: TextIO) -> int:
    """sdlc-manager context: el mismo compositor y los mismos errores que la herramienta."""
    hook_format = args.format == HOOK_FORMAT
    default_budget = HOOK_BUDGET if hook_format else DEFAULT_MAX_CHARS
    try:
        request = TaskContextInput.model_validate(
            {
                "project_id": args.project_id,
                "phase": args.phase,
                "files": list(args.file),
                "event": args.event,
                "task": args.task,
                "include_manual": list(args.include_manual),
                "max_chars": args.max_chars or default_budget,
            }
        )
    except ValidationError as error:
        return _context_error(
            ErrorCode.INVALID_ARGUMENT,
            validation_error_message(error),
            stdout,
            CliExitCode.REJECTED,
        )
    project_root = Path(args.project_root).expanduser().resolve()
    expected = None
    if args.expect_realm:
        expected = (args.expect_realm, tuple(args.expect_catalog))
        project_root = next(
            (
                parent
                for parent in (project_root, *project_root.parents)
                if (parent / ".git").exists() or (parent / ".sdlc-manager").is_dir()
            ),
            project_root,
        )
    # La raiz del proyecto viene del CLI (D-43); project: se resuelve contra ella (D-40).
    try:
        settings = get_settings().model_copy(update={"project_root": project_root})
        container = build_container(
            settings,
            initialize_schema=False,
            migrate=settings.auto_migrate,
            expected_catalog=expected,
        )
        context = container.task_context.compose(request)
    except SdlcError as error:
        stderr.write(f"sdlc-manager: contexto rechazado: {error.message}\n")
        code = CliExitCode.ERROR_RETRYABLE if error.retryable else CliExitCode.REJECTED
        return _context_error(error.code, error.message, stdout, code, error.retryable)
    except Exception:
        stderr.write("sdlc-manager: no fue posible componer el contexto\n")
        return _context_error(
            ErrorCode.INTERNAL_ERROR,
            "No fue posible componer el contexto",
            stdout,
            CliExitCode.ERROR_FATAL,
        )
    if hook_format:
        stdout.write(render_hook(context, request.max_chars))
    else:
        payload = context.model_dump(mode="json")
        stdout.write(json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n")
    stdout.flush()
    return int(CliExitCode.INFO)


def _run_export(args: argparse.Namespace, stdout: TextIO, stderr: TextIO) -> int:
    """sdlc-manager export: errores en el JSON de D-10, sin rutas ni trazas."""

    def preview(report: dict[str, Any]) -> None:
        stderr.write(json.dumps(report, ensure_ascii=False) + "\n")
        stderr.flush()

    try:
        result = execute_export(args, os.environ, Path.home(), preview)
    except SdlcError as error:
        # Los detalles variables de catalogos o del usuario solo van en un plan validado.
        message = {
            ErrorCode.CATALOG_INVALID: "Catalogo o ruta de catalogo no validos",
            ErrorCode.EXPORT_CONFLICT: "Conflicto: consulta export plan y los recibos",
            ErrorCode.INVALID_ARGUMENT: "Argumento o vinculacion de exportacion no valido",
            ErrorCode.REALM_MISMATCH: "Ambito incompatible; verifica --confirm-realm",
            ErrorCode.UNSAFE_PATH: "Ruta de exportacion no permitida",
            ErrorCode.CATALOG_NOT_FOUND: "No hay un catalogo disponible",
        }.get(error.code, "No fue posible realizar la exportacion")
        stderr.write(f"sdlc-manager: exportacion rechazada: {message}\n")
        code = CliExitCode.ERROR_RETRYABLE if error.retryable else CliExitCode.REJECTED
        return _context_error(error.code, message, stdout, code, error.retryable)
    except (SettingsError, ValidationError, RuntimeError, ValueError):
        return _context_error(
            ErrorCode.INVALID_ARGUMENT,
            "Configuracion de exportacion no valida",
            stdout,
            CliExitCode.REJECTED,
        )
    except OSError:
        stderr.write("sdlc-manager: exportacion rechazada: error de sistema de archivos\n")
        return _context_error(
            ErrorCode.INTERNAL_ERROR,
            "Error de sistema de archivos durante la exportacion",
            stdout,
            CliExitCode.ERROR_FATAL,
        )
    except Exception:
        stderr.write("sdlc-manager: error interno durante la exportacion\n")
        return _context_error(
            ErrorCode.INTERNAL_ERROR,
            "Error interno durante la exportacion",
            stdout,
            CliExitCode.ERROR_FATAL,
        )
    return _write_integration_result(result, stdout, int(CliExitCode.INFO))


def _context_error(
    code: ErrorCode, message: str, stdout: TextIO, exit_code: CliExitCode, retryable: bool = False
) -> int:
    # Mismo JSON que D-10 para cualquier formato: un hook no recibe una traza.
    stdout.write(error_json(code, message, retryable) + "\n")
    stdout.flush()
    return int(exit_code)


def _catalog_result(status: str, **fields: object) -> dict[str, object]:
    return {"status": status, **fields}


def _write_integration_result(result: dict[str, object], stdout: TextIO, code: int) -> int:
    stdout.write(
        json.dumps(result, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
    )
    stdout.flush()
    return code


class _ExportArgumentError(ValueError):
    pass


class _ExportParser(argparse.ArgumentParser):
    def error(self, message: str) -> Never:
        raise _ExportArgumentError()


def _build_parser(export_mode: bool = False) -> argparse.ArgumentParser:
    parser = (_ExportParser if export_mode else argparse.ArgumentParser)(prog="sdlc-manager")
    commands = parser.add_subparsers(dest="command", required=True)
    event = commands.add_parser("event", help="Procesa eventos normalizados del SDLC")
    event_commands = event.add_subparsers(dest="event_command", required=True)
    process = event_commands.add_parser("process", help="Procesa un evento")
    process.add_argument(
        "--stdin",
        action="store_true",
        required=True,
        help="Lee un unico evento JSON desde stdin",
    )
    hook = commands.add_parser("hook", help="Ejecuta un adaptador automatico de proveedor")
    hook.add_argument("provider", choices=("codex", "kiro", "claude-code"))
    hook.add_argument(
        "--event",
        default=None,
        choices=("PostToolUse", "SessionStart", "UserPromptSubmit", "PostFileSave"),
    )
    hook.add_argument("--format", choices=("raw", "claude"), default="raw")
    integrations = commands.add_parser(
        "integrations", help="Administra integraciones de proveedores"
    )
    integration_commands = integrations.add_subparsers(dest="integration_command", required=True)
    for name, help_text in (
        ("list", "Lista el estado de las integraciones"),
        ("plan", "Genera un plan sin modificar archivos"),
        ("install", "Instala recursos propios de SDLC Manager"),
        ("uninstall", "Retira solamente recursos propios"),
    ):
        command = integration_commands.add_parser(name, help=help_text)
        command.add_argument(
            "providers", nargs="*", choices=("codex", "kiro", "opencode", "claude-code")
        )
        command.add_argument("--scope", choices=("project", "user"), default="project")
        command.add_argument("--project-id")
        command.add_argument("--project-root")
    _add_catalog_parser(commands)
    _add_context_parser(commands)
    add_export_parser(commands)
    init = commands.add_parser(
        "init", help="Instala la integracion automatica de un proveedor en el proyecto"
    )
    init.add_argument("providers", nargs="+", choices=("codex", "kiro", "opencode", "claude-code"))
    init.add_argument("--scope", choices=("project", "user"), default="project")
    init.add_argument("--project-id")
    init.add_argument("--project-root")
    status = integration_commands.add_parser(
        "status", help="Muestra el estado de las integraciones"
    )
    status.add_argument(
        "providers", nargs="*", choices=("codex", "kiro", "opencode", "claude-code")
    )
    status.add_argument("--scope", choices=("project", "user"), default="project")
    status.add_argument("--project-id")
    status.add_argument("--project-root")
    return parser


def _add_catalog_parser(commands: Any) -> None:
    catalog = commands.add_parser("catalog", help="Valida el catalogo y vincula perfiles")
    catalog_commands = catalog.add_subparsers(dest="catalog_command", required=True)
    validate = catalog_commands.add_parser("validate", help="Valida el catalogo activo")
    bind = catalog_commands.add_parser("bind", help="Vincula el proyecto a un perfil")
    bind.add_argument("--project-root", default=".")
    bind.add_argument("--profile", required=True)
    for command in (validate, bind):
        command.add_argument(
            "--catalog-path",
            action=APPEND,
            default=[],
            help="Raiz del catalogo; reemplaza SDLC_MANAGER_CATALOG_PATHS (repetible)",
        )


def _add_context_parser(commands: Any) -> None:
    context = commands.add_parser(
        "context", help="Contexto de una tarea: perfil, steerings, reglas, skills y gates"
    )
    context.add_argument("--project-root", default=".")
    context.add_argument("--expect-realm", help="Ambito esperado por el hook exportado")
    context.add_argument("--expect-catalog", action=APPEND, default=[])
    context.add_argument("--project-id", help="Por defecto, el de .sdlc-manager/config.json")
    context.add_argument("--phase", required=True, help="Etapa del workflow o evento del SDLC")
    context.add_argument("--file", action=APPEND, default=[], help="Ruta relativa (repetible)")
    context.add_argument("--event")
    context.add_argument("--task", help="Descripcion breve de la tarea")
    context.add_argument(
        "--include-manual", action=APPEND, default=[], help="Steering o skill por id"
    )
    context.add_argument("--max-chars", type=int, help="Por defecto 6000 en json y 2400 en hook")
    context.add_argument("--format", choices=("json", HOOK_FORMAT), default="json")


def _run_hook(args: argparse.Namespace) -> int:
    from integrations.common.hook_runner import run_native_event

    if args.provider == "codex":
        from integrations.codex.plugin.hooks.event import format_codex_output

        event_name = args.event or "UserPromptSubmit"
        return run_native_event(
            "codex",
            lambda result: format_codex_output(result, event_name),
        )
    if args.provider == "kiro":
        from integrations.kiro.kiro_event_adapter import (
            format_kiro_exit_code,
            format_kiro_output,
        )

        return run_native_event(
            "kiro",
            format_kiro_output,
            default_event_type="file_changed",
            require_affected_files=False,
            exit_code_formatter=format_kiro_exit_code,
        )
    from integrations import __file__ as integrations_file

    module_path = Path(integrations_file).parent / "claude-code" / "hook_event.py"
    module_spec = importlib.util.spec_from_file_location(
        "sdlc_manager_claude_hook_event", module_path
    )
    if module_spec is None or module_spec.loader is None:
        raise RuntimeError("no se encontro el adaptador de Claude Code")
    module = importlib.util.module_from_spec(module_spec)
    module_spec.loader.exec_module(module)
    format_claude_output = module.__dict__["format_claude_output"]

    claude_formatter = cast(Callable[[dict[str, Any], str], str], format_claude_output)

    event_name = args.event or "PostToolUse"
    formatter = None
    if args.format == "claude":

        def format_result(result: dict[str, Any]) -> str:
            return claude_formatter(result, event_name)

        formatter = format_result
    return run_native_event("claude-code", formatter)


def _read_payload(stdin: BinaryIO) -> tuple[object | None, EventProcessingResult | None]:
    raw = stdin.read(MAX_STDIN_BYTES + 1)
    if len(raw) > MAX_STDIN_BYTES:
        return None, _result(
            EventProcessingStatus.REJECTED,
            "La entrada supera el limite permitido",
            "INPUT_TOO_LARGE",
        )
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None, _result(
            EventProcessingStatus.REJECTED,
            "La entrada no es UTF-8 valida",
            "INVALID_UTF8",
        )
    try:
        return json.loads(text), None
    except json.JSONDecodeError:
        return None, _result(
            EventProcessingStatus.REJECTED,
            "La entrada no contiene JSON valido",
            "INVALID_JSON",
        )


def _result(
    status: EventProcessingStatus,
    explanation: str,
    error_code: str,
) -> EventProcessingResult:
    return EventProcessingResult(
        event_id=None,
        status=status,
        decision=None,
        explanation=explanation,
        error_code=error_code,
        retryable=False,
        processed_at=datetime.now(UTC),
    )


def _write_result(result: EventProcessingResult, stdout: TextIO) -> int:
    payload = json.dumps(
        result.model_dump(mode="json"),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    stdout.write(f"{payload}\n")
    stdout.flush()
    return _exit_code(result)


def _exit_code(result: EventProcessingResult) -> int:
    if result.status in {
        EventProcessingStatus.REJECTED,
        EventProcessingStatus.UNSUPPORTED,
    }:
        return int(CliExitCode.REJECTED)
    if result.status == EventProcessingStatus.ERROR:
        return int(CliExitCode.ERROR_RETRYABLE if result.retryable else CliExitCode.ERROR_FATAL)
    if result.decision == EvaluationResult.PASS:
        return int(CliExitCode.PASS)
    if result.decision == EvaluationResult.WARN:
        return int(CliExitCode.WARN)
    if result.decision == EvaluationResult.BLOCK:
        return int(CliExitCode.BLOCK)
    return int(CliExitCode.INFO)
