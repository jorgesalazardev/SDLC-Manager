# Evidencia de validación local de SPEC-016 (robustez del núcleo)

## Alcance

Validación local de las tareas 1 a 8 de SPEC-016 en la rama `feat/spec-016-core-robustness`, sobre `main` `d71b0f2`. La tarea 9 (validación manual en Kiro Crew, D-09) y el cierre de la tarea 10 siguen pendientes. Falta además la ejecución de CI en GitHub Actions cuando se abra la PR.

## Validación local (2026-12-13)

Python 3.12, MCP SDK 2.3.0, SQLAlchemy 2.1.10:

```text
uv run pytest                 174 passed, 1 skipped (Docker, opt-in)
uv run ruff check .           PASS
uv run ruff format --check .  PASS
uv run mypy src               PASS (46 archivos)
```

## Reproducciones antes y después

| Caso | `main` `d71b0f2` | SPEC-016 |
|---|---|---|
| `RuntimeError` forzado en `get_applicable_rules`, mismo `event_id` dos veces | `ERROR` y luego `DUPLICATE`; tras recuperarse sigue `DUPLICATE` | `ERROR` reintentable las dos veces; tras recuperarse `PROCESSED` y luego `DUPLICATE` |
| `customize_sdlc_workflow` con un gate sin `name` (MCP) | `INTERNAL_ERROR`; queda un workflow `DRAFT` y una etapa huérfanos | `INVALID_ARGUMENT` "Falta el campo obligatorio stages[0].gates[0].name"; sin filas nuevas |
| `customize` con fallo en la última escritura (`projects.save`) | Quedan workflow, etapa y gate huérfanos | Se revierte todo; sin filas nuevas |
| `python -m sdlc_manager` con una herramienta que hace `print()` | `stdout` recibe `STRAY-STDOUT` y el cliente no puede parsear la línea | Todas las líneas de `stdout` son JSON-RPC; el `print` va a `stderr` |

## Validación manual en Kiro Crew (tarea 9, 2026-12-13)

Jorge registró el servidor con el transporte `stdio` oficial. `sdlc-manager` quedó "En línea" con 21 herramientas y una prueba de 10 llamadas por un flujo real respondió sin cuelgues ni desconexiones. El paso 10, `create_sprint` con `project_id: "abc"`, devolvió texto plano de Pydantic (`MCP tool error: ... validation error ... errors.pydantic.dev`) en lugar del JSON de D-10.

Causa: el SDK valida los argumentos antes de invocar la herramienta, así que `tool_errors` no interviene. La prueba de protocolo existente solo comprobaba `is_error is True`.

Corrección: `StructuredErrorMCPServer.call_tool` (`src/sdlc_manager/mcp/errors.py`) traduce esos errores a `INVALID_ARGUMENT` con un mensaje breve de campo y motivo. La prueba por `stdio` ahora exige el JSON en UUID inválido, campo requerido faltante, objeto `input` ausente, tipo erróneo y varios errores a la vez, y comprueba que `create_sprint` sigue publicando su `inputSchema`. Con el código anterior (`dc15983`) y estas pruebas, fallan 2 pruebas; con la corrección pasan.

| Caso por `stdio` | Antes (`dc15983`) | Después |
|---|---|---|
| `create_sprint` con `project_id: "abc"` | `Error executing tool create_sprint: 1 validation error ... errors.pydantic.dev` | `{"error_code": "INVALID_ARGUMENT", "message": "Argumentos invalidos: input.project_id: debe ser un UUID valido", "retryable": false}` |
| `create_sprint` sin `name` | texto plano de Pydantic | `INVALID_ARGUMENT`, `input.name: campo obligatorio` |
| `create_user_story` con `acceptance_criteria` como texto | texto plano de Pydantic | `INVALID_ARGUMENT`, `input.acceptance_criteria: debe ser una lista` |

Validación local después de la corrección (2026-12-14):

```text
uv run pytest                 175 passed, 1 skipped (Docker, opt-in), cobertura 86%
uv run ruff check .           PASS
uv run ruff format --check .  PASS
uv run mypy src               PASS (46 archivos)
```

Pendiente: repetir el paso 10 en Kiro Crew con esta corrección y cerrar la tarea 9 (D-09). D-09 no queda afectada: el transporte oficial funcionó.
