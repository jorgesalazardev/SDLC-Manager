from __future__ import annotations

import functools
import json
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.context import Context
from mcp.server.mcpserver.exceptions import ToolError
from mcp.shared.exceptions import MCPError
from mcp_types import INVALID_PARAMS, CallToolResult, TextContent
from pydantic import ValidationError
from pydantic_core import ErrorDetails

from ..domain.errors import ErrorCode, SdlcError

logger = logging.getLogger(__name__)

ToolFunction = Callable[..., Awaitable[dict[str, Any]]]


def error_payload(code: ErrorCode, message: str, retryable: bool) -> dict[str, Any]:
    """Payload estable de D-10: {error_code, message, retryable}."""
    return {"error_code": code.value, "message": message, "retryable": retryable}


def error_json(code: ErrorCode, message: str, retryable: bool = False) -> str:
    return json.dumps(error_payload(code, message, retryable), ensure_ascii=False, sort_keys=True)


def error_result(code: ErrorCode, message: str, retryable: bool) -> CallToolResult:
    """Construye el resultado `is_error` con un payload estable y sin detalles internos."""
    payload = error_payload(code, message, retryable)
    return CallToolResult(
        content=[
            TextContent(type="text", text=json.dumps(payload, ensure_ascii=False, sort_keys=True))
        ],
        structured_content=payload,
        is_error=True,
    )


def tool_errors(function: ToolFunction) -> ToolFunction:
    """Traduce los errores de una herramienta a un resultado MCP estructurado."""

    @functools.wraps(function)
    async def wrapper(*args: Any, **kwargs: Any) -> Any:
        try:
            return await function(*args, **kwargs)
        except MCPError:
            raise
        except SdlcError as error:
            return error_result(error.code, error.message, error.retryable)
        except Exception:
            # La traza queda solo en stderr; el cliente recibe un mensaje generico.
            logger.exception("Error inesperado en la herramienta %s", function.__name__)
            return error_result(ErrorCode.INTERNAL_ERROR, "Error interno del servidor", False)

    return wrapper


_MUST_BE_OBJECT = "debe ser un objeto"
_MUST_BE_UUID = "debe ser un UUID valido"

# Motivos en espanol por tipo de error de Pydantic. Solo se usan datos del esquema
# (limites), nunca el valor recibido, para no devolver datos del cliente.
_REASONS: dict[str, str] = {
    "missing": "campo obligatorio",
    "string_type": "debe ser texto",
    "int_type": "debe ser un entero",
    "float_type": "debe ser un numero",
    "bool_type": "debe ser booleano",
    "list_type": "debe ser una lista",
    "dict_type": _MUST_BE_OBJECT,
    "model_type": _MUST_BE_OBJECT,
    "model_attributes_type": _MUST_BE_OBJECT,
    "string_pattern_mismatch": "formato no permitido",
    "datetime_type": "debe ser una fecha ISO",
    "datetime_parsing": "debe ser una fecha ISO",
    "uuid_type": _MUST_BE_UUID,
    "uuid_parsing": _MUST_BE_UUID,
    "enum": "valor no permitido",
    "literal_error": "valor no permitido",
}
_LIMITS: dict[str, tuple[str, str]] = {
    "string_too_short": ("min_length", "debe tener al menos {n} caracteres"),
    "string_too_long": ("max_length", "debe tener como maximo {n} caracteres"),
    "too_short": ("min_length", "debe tener al menos {n} elementos"),
    "too_long": ("max_length", "debe tener como maximo {n} elementos"),
    "greater_than": ("gt", "debe ser mayor que {n}"),
    "greater_than_equal": ("ge", "debe ser mayor o igual que {n}"),
    "less_than": ("lt", "debe ser menor que {n}"),
    "less_than_equal": ("le", "debe ser menor o igual que {n}"),
}
_MAX_REPORTED_ERRORS = 5


def _field_path(location: tuple[int | str, ...]) -> str:
    path = ""
    for part in location:
        if isinstance(part, int):
            path += f"[{part}]"
        else:
            path += f".{part}" if path else str(part)
    return path or "argumentos"


def _reason(error: ErrorDetails) -> str:
    kind = error["type"]
    if kind == "value_error":
        # Mensaje del propio validador (p. ej. parse_uuid); no incluye el valor recibido.
        detail = str(error.get("ctx", {}).get("error", "")).strip()
        if "UUID" in detail:
            return _MUST_BE_UUID
        return detail or "valor invalido"
    if kind in _LIMITS:
        key, template = _LIMITS[kind]
        limit = error.get("ctx", {}).get(key)
        if limit is not None:
            return template.format(n=limit)
    return _REASONS.get(kind, "valor invalido")


def validation_error_message(error: ValidationError) -> str:
    """Resume un error de validacion de argumentos como 'campo: motivo; ...'."""
    details = error.errors(include_url=False, include_input=False)
    parts = [
        f"{_field_path(item['loc'])}: {_reason(item)}" for item in details[:_MAX_REPORTED_ERRORS]
    ]
    remaining = len(details) - len(parts)
    if remaining > 0:
        parts.append(f"y {remaining} error(es) mas")
    return "Argumentos invalidos: " + "; ".join(parts)


class StructuredErrorMCPServer(MCPServer):
    """MCPServer que devuelve los errores de validacion de argumentos como JSON (D-10).

    El SDK valida los argumentos contra el modelo de cada herramienta antes de
    invocarla, asi que el decorador `tool_errors` nunca ve esos errores: el SDK los
    responde como texto plano "Error executing tool ...".

    Punto unico de correccion: se sobrescribe `call_tool`, metodo publico de
    `MCPServer` que su manejador interno de `tools/call` invoca. Se depende de que el
    SDK senale una validacion fallida con `ToolError` cuyo `__cause__` es un
    `ValidationError` (MCP SDK 2.3.0, `tools/base.py`). Si eso cambia, el peor caso es
    volver al texto plano anterior; las pruebas de protocolo por stdio lo detectan.
    Las firmas y el `inputSchema` de las herramientas no cambian.
    """

    async def call_tool(
        self,
        name: str,
        arguments: dict[str, Any],
        context: Context[Any, Any] | None = None,
    ) -> Any:
        try:
            return await super().call_tool(name, arguments, context)
        except ToolError as error:
            cause = error.__cause__
            if isinstance(cause, ValidationError):
                return error_result(
                    ErrorCode.INVALID_ARGUMENT, validation_error_message(cause), False
                )
            raise

    async def get_prompt(
        self,
        name: str,
        arguments: dict[str, Any] | None = None,
        context: Context[Any, Any] | None = None,
    ) -> Any:
        # Los prompts son skills del catalogo: uno inexistente, en borrador o de otro
        # ambito responde el mismo contrato que los recursos (D-36), sin traza.
        if name not in {prompt.name for prompt in await self.list_prompts()}:
            message = f"Prompt no encontrado en el catalogo activo: {name}"
            raise MCPError(
                code=INVALID_PARAMS, message=error_json(ErrorCode.CATALOG_NOT_FOUND, message)
            )
        return await super().get_prompt(name, arguments, context)
