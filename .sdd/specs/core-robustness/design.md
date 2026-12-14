# Diseño: robustez del núcleo

## Overview

Tres correcciones pequeñas e independientes, en este orden: errores del procesador, transacciones por caso de uso y transporte `stdio`. Cada una empieza con una prueba de regresión que reproduce el fallo antes del cambio.

```mermaid
flowchart LR
    IN[MCP / CLI / hooks] --> EP[SdlcEventProcessor]
    IN --> WS[WorkflowService]
    IN --> SS[SdlcService]
    EP --> UOW[UnitOfWork]
    WS --> UOW
    SS --> UOW
    UOW --> REPO[Repositorios SQLAlchemy]
    REPO --> DB[(SQLite)]
    MCPT[MCPServer.run stdio] -. reemplaza .-> OLD[stdio_transport.py]
```

## 1. Errores del procesador de eventos

### Comportamiento actual

`SdlcEventProcessor.process` (`application/services/event_processor.py:44-81`):

1. Busca `event_id` en `EventRepository` (líneas 46-57). Si existe con el mismo hash, devuelve el resultado guardado con `status=DUPLICATE`.
2. Ejecuta `_dispatch`. `ApplicationError` produce `ERROR` / `APPLICATION_ERROR` no reintentable (líneas 63-70). Cualquier otra excepción cae en `except Exception` (líneas 71-78): `ERROR` / `PROCESSING_ERROR` reintentable, sin log.
3. Siempre llama a `_persist` (línea 80), que guarda el evento (`events.save`, líneas 304-311) y la auditoría (líneas 312-324).

Por eso un fallo transitorio queda guardado y el reintento devuelve `DUPLICATE` con salida 0 en el CLI.

### Regla (D-25, aceptada 2026-12-10)

| Resultado | ¿Definitivo? | ¿Se guarda en `EventRepository`? | Reintento |
|---|---|---|---|
| `PROCESSED` | Sí | Sí | `DUPLICATE` |
| `REJECTED`, `UNSUPPORTED` | Sí | Sí | `DUPLICATE` |
| `ERROR` / `APPLICATION_ERROR` (`retryable=False`) | Sí | Sí | `DUPLICATE` |
| `ERROR` / `PROCESSING_ERROR` (`retryable=True`) | No | **No** | Se vuelve a procesar |

Razones:
- `retryable=True` significa que quien llama puede reintentar; guardar el fallo anula esa promesa.
- Los resultados definitivos dependen solo de la entrada o de datos que no cambian solos, así que devolver el resultado guardado es correcto.
- No hace falta un estado nuevo ni migración: solo se deja de escribir una fila.

Cambio en `process`: antes de `_persist`, si `result.status == ERROR and result.retryable`, registrar el error y persistir solo la auditoría. Para no duplicar lógica, `_persist` recibe un indicador `persist_event: bool = True`.

### Log

```python
logger = logging.getLogger(__name__)
...
except Exception:
    logger.exception(
        "Error inesperado procesando el evento %s (%s)",
        event.event_id,
        event.event_type.value,
    )
```

- `logger.exception` incluye la traza solo en el log; la respuesta al cliente sigue con el mensaje genérico actual.
- El servidor MCP ya configura `logging.basicConfig(stream=sys.stderr, ...)` (`mcp/server.py:320`). El CLI no configura `logging`; sin configuración, Python envía `ERROR` a `stderr` con su manejador de último recurso. La tarea 2 agrega una prueba que lo comprueba en el CLI.
- No se registra el payload: puede traer rutas o contexto del proyecto.

### Efecto secundario parcial dentro de `_dispatch`

Si `_dispatch` ya escribió algo (por ejemplo `evaluate_gate` guarda evaluación y auditoría, `sdlc_service.py:272-294`) y luego falla, esas escrituras quedan. La sección 2 lo cubre: `process` abre una unidad de trabajo que abarca `_dispatch` y `_persist`.

## 2. Transacción por caso de uso

### Comportamiento actual

- `session_scope` (`infrastructure/database/db.py:43-53`) crea una sesión, confirma al salir y revierte si hay excepción.
- Los diez repositorios SQLAlchemy lo usan en cada método (33 usos), así que cada `save_*` confirma por su cuenta.
- `WorkflowService.customize` (`workflow_service.py:90-169`) encadena `save_workflow` (línea 106), `save_stage` (117), `save_gate` (133), `save_exception` (152) y `projects.save` (168). Un `KeyError` en `gate_data["name"]` (línea 138) ocurre después de guardar el workflow y la etapa.

### Diseño: sesión ambiente (equivalente a `@Transactional` de Spring)

```mermaid
sequenceDiagram
    participant S as WorkflowService.customize
    participant U as SqlAlchemyUnitOfWork
    participant R as Repositorios
    S->>U: with unit_of_work
    U->>U: abre Session y la publica en ContextVar
    S->>R: save_workflow / save_stage / save_gate
    R->>U: session_scope ve la sesion ambiente: usa, flush, no confirma
    alt sin excepcion
        U->>U: commit
    else excepcion
        U->>U: rollback
    end
```

- **Puerto:** `domain/ports/unit_of_work.py` con `UnitOfWork(Protocol)`: `__enter__` y `__exit__`, sin tipos de SQLAlchemy. Así `application` no depende de `infrastructure`.
- **Implementación:** `SqlAlchemyUnitOfWork(factory)` en `infrastructure/database/db.py`. Usa un `contextvars.ContextVar[Session | None]`.
- **`session_scope`:** si hay sesión ambiente, la entrega y al salir hace `flush()` (para que las lecturas posteriores con `select` vean lo escrito, porque la fábrica usa `autoflush=False`, `db.py:36`); no confirma ni cierra. Si no hay sesión ambiente, mantiene el comportamiento actual. Ningún repositorio cambia.
- **Inyección:** `container.py:39-82` crea la unidad de trabajo y la pasa a `WorkflowService`, `SdlcService` y `SdlcEventProcessor`. Para no romper pruebas que construyen servicios a mano, el parámetro es opcional y por defecto usa una unidad de trabajo nula (`nullcontext`).
- **Anidamiento:** si un caso de uso con unidad de trabajo llama a otro, el interno detecta la sesión ambiente y no confirma; solo el externo confirma o revierte.

### Casos de uso que escriben en varias operaciones

| Caso de uso | Escrituras | Archivo |
|---|---|---|
| `WorkflowService.customize` | workflow, etapas, gates, excepciones, proyecto | `workflow_service.py:106-168` |
| `SdlcEventProcessor.process` | despacho (evaluaciones, auditoría) + evento + auditoría | `event_processor.py:59-80`, `_persist` 303-324 |
| `SdlcService.evaluate_gate` | evaluación + auditoría (+ auditoría de bloqueo) | `sdlc_service.py:272-294` |
| `SdlcService.register_evidence` | evidencia + auditoría | `sdlc_service.py:406-416` |
| `SdlcService.verify_evidence` | evidencia + auditoría | `sdlc_service.py:426-443` |
| `WorkflowInitializer.install` (arranque) | workflow, etapas, gates, excepciones, proyectos | `infrastructure/workflow/loader.py:99-147` |

Los métodos de una sola escritura (`create_project`, `register_experience`, etc.) no cambian: su única llamada ya es atómica.

### Validación previa (D-26, aceptada 2026-12-10)

Leer y validar `code`, `name` de etapas y gates, y `gate_code`, `code`, `reason` de excepciones antes de `save_workflow`. Si falta algo, `SdlcError(INVALID_ARGUMENT, ...)`. Es una mejora del mensaje; la atomicidad la garantiza la transacción aunque haya otros fallos (por ejemplo, de base de datos).

### Alternativas descartadas

- Pasar la `Session` como parámetro a cada método de repositorio: cambia los diez puertos y todos los servicios.
- Un framework de unidad de trabajo o inyección de dependencias: innecesario para un proceso local con SQLite.
- Decorador transaccional sobre las herramientas MCP: deja fuera al CLI y a los hooks, que llaman al procesador directamente (`cli.py:65`).

### Desviaciones de la implementación (2026-12-13)

Mínimas y forzadas por el código real:

1. **Forma del puerto.** `UnitOfWork` expone `transaction() -> AbstractContextManager[None]` en lugar de `__enter__` / `__exit__` sobre el propio objeto. El contenedor comparte una sola instancia entre servicios y los casos de uso se anidan (`process` llama a `evaluate_gate`); con un gestor por llamada no hace falta guardar estado de reentrada en la instancia. `NullUnitOfWork` vive junto al puerto (`domain/ports/unit_of_work.py`), solo con la biblioteca estándar.
2. **Sesión ambiente ligada a su fábrica.** El `ContextVar` guarda `(fábrica, sesión)` y `session_scope` solo reutiliza la sesión si la fábrica es la misma. Evita que, con dos contenedores sobre bases distintas en el mismo proceso (pruebas), un repositorio escriba en la base equivocada.
3. **Dos transacciones en `SdlcEventProcessor.process`.** Una sola transacción que abarque `_dispatch` y `_persist` confirmaría las escrituras parciales de un despacho fallido junto con la auditoría del error. Sin depender de `SAVEPOINT` en SQLite: la primera transacción cubre despacho + evento + auditoría y se confirma solo si todo sale bien; si el despacho falla, se revierte entera y el resultado de error (auditoría, y el evento solo si es definitivo) se guarda en una segunda transacción. Un fallo al guardar el resultado después de un despacho correcto se revierte y se propaga, como antes.
4. **Validación previa (D-26).** Se ejecuta antes incluso de leer el proyecto. Las posiciones usan rutas JSON con índice desde 0 (`stages[0].gates[1].name`). Las comprobaciones `isinstance(..., dict)` que estaban dentro del bucle de escritura se retiraron porque la validación previa ya las cubre.
5. **Revisión del diff.** Los cuerpos de `customize`, `evaluate_gate`, `register_evidence`, `verify_evidence` e `install` solo se sangraron dentro de `with self.unit_of_work.transaction():`; `git diff -w` muestra el cambio real.

## 3. Transporte `stdio` oficial (D-09)

### Comportamiento actual

- `mcp/server.py:35` importa `run_stdio` de `mcp/stdio_transport.py` y `main` lo llama (`server.py:321`).
- `stdio_transport.py` implementa lector en hilo, colas y escritura directa a `sys.stdout` (líneas 25-58), y usa `server._lowlevel_server` (línea 72).
- `tests/integration/test_mcp_official_stdio.py` arranca un proceso con `server.run("stdio")` y una herramienta `noisy` que hace `print("STRAY-STDOUT")`: las tres respuestas son JSON-RPC válidas y `STRAY-STDOUT` no aparece en `stdout`.

### Cambio propuesto

1. `main` llama a `server.run(transport="stdio")` y se borra `stdio_transport.py`.
2. La prueba de `print()` pasa a usar el punto de entrada real (`python -m sdlc_manager`) en lugar de un proceso `-c` con `server.run`.
3. Revisar que las migraciones de arranque (`__main__.py:18-20`) no escriban en `stdout`; la prueba de `stdio` con `SDLC_MANAGER_AUTO_MIGRATE=true` lo cubre si valida que todas las líneas de `stdout` son JSON-RPC.

### Validación manual en Kiro Crew

Jorge quiere probar el transporte oficial en Kiro Crew antes de aceptar D-09. La tarea 9 registra el servidor con el transporte oficial en la configuración global de MCP de Crew, ejecuta `health_check`, una herramienta con error de dominio y `process_sdlc_event`, y anota el resultado. Si aparece un problema real, se aplica el criterio 2 del Requirement 6 de SPEC-012: documentarlo y conservar el transporte propio con una prueba que lo reproduzca.

## Pruebas

| Requisito | Prueba de regresión (falla antes, pasa después) |
|---|---|
| 1, 4 | `tests/integration/test_event_processor.py`: forzar `RuntimeError` en `get_applicable_rules`, procesar dos veces el mismo `event_id`; hoy la segunda es `DUPLICATE`, se espera `ERROR` / `PROCESSING_ERROR` reintentable las dos veces. |
| 1 | Misma situación por CLI (`event process --stdin`): hoy 51 y luego 0; se espera 51 y 51, y un mensaje en `stderr` con el `event_id`. |
| 1 | Un evento `PROCESSED` reenviado sigue siendo `DUPLICATE` (prueba existente `test_event_result_survives_container_restart`). |
| 2, 5 | `customize_sdlc_workflow` por MCP con un gate sin `name`: hoy queda un `DRAFT` derivado; se espera el mismo número de filas en `TFLUJOSDLC`, `TETAPASDLC` y `TGATESDLC` antes y después. |
| 5 | Unidad de trabajo: dos escrituras, excepción, ninguna persiste; sin excepción, ambas persisten; lectura dentro de la transacción ve lo escrito. |
| 6 | Gate sin `name`: respuesta `INVALID_ARGUMENT` que nombra el campo. |
| 3 | `python -m sdlc_manager` como subproceso: apretón de manos, `tools/list`, herramienta con `print()`, EOF limpio y todas las líneas de `stdout` JSON-RPC. |

## Correctness Properties

1. Un fallo reintentable nunca se presenta como éxito ni como duplicado.
2. Un resultado definitivo reenviado siempre devuelve `DUPLICATE`.
3. Un caso de uso que falla no deja escrituras parciales.
4. Una lectura dentro de una transacción ve las escrituras de esa misma transacción.
5. `stdout` solo contiene mensajes JSON-RPC.

## 4. Errores de validación de argumentos como JSON (D-10)

### Hallazgo (validación manual en Kiro Crew, tarea 9, 2026-12-13)

En la prueba de punta a punta en Kiro Crew, `create_sprint` con `project_id: "abc"` devolvió texto plano `MCP tool error: Error executing tool create_sprint: 1 validation error ...` con el enlace a `errors.pydantic.dev`, no el JSON `{error_code, message, retryable}` de D-10.

### Causa confirmada

- El SDK MCP 2.3.0 valida los argumentos contra el modelo generado desde la firma (`Tool.run`, `mcp/server/mcpserver/tools/base.py:152-156`) **antes** de invocar la función. Si falla, lanza `ToolError("Error executing tool <nombre>: <ValidationError>")`.
- `_handle_call_tool` (`mcp/server/mcpserver/server.py:437-456`) captura ese `ToolError` y responde `isError=true` con `str(exc)` como texto. El cliente de Crew antepone `MCP tool error:`.
- El decorador `tool_errors` envuelve la función de la herramienta, que nunca llega a ejecutarse, así que no puede traducir el error.
- Por qué no lo detectó la suite: `test_mcp_stdio_accepts_json_uuid_and_detects_generic_policy` (`tests/integration/test_mcp_protocol.py`) solo afirmaba `is_error is True` para el UUID inválido, sin revisar el contenido.

### Cambio implementado

1. `StructuredErrorMCPServer(MCPServer)` en `mcp/errors.py` sobrescribe el método público `call_tool`, que `_handle_call_tool` invoca. Si el `ToolError` tiene como `__cause__` un `ValidationError`, devuelve `error_result(INVALID_ARGUMENT, mensaje, retryable=False)`; cualquier otro `ToolError` (por ejemplo, herramienta inexistente) se propaga sin cambios.
2. `validation_error_message` arma un mensaje breve `Argumentos invalidos: <campo>: <motivo>; ...` (máximo 5 errores). Usa la ruta del campo y el tipo de error de Pydantic, nunca el valor recibido, y no incluye enlaces ni trazas.
3. `create_server` y `get_server_for_tests` (`mcp/server.py`) construyen `StructuredErrorMCPServer`. Es un solo punto: no se tocan las 21 herramientas y se conserva el `inputSchema` completo de cada una.

Dependencia del SDK: se usa `call_tool`, que es público, pero se asume que una validación fallida llega como `ToolError` con `__cause__` igual a `ValidationError`. Si una versión futura del SDK lo cambia, el peor caso es volver al texto plano; la prueba de protocolo por `stdio` lo detectaría.

### Alternativas descartadas

- Cambiar las firmas a `dict` y validar dentro de cada herramienta: pierde o duplica el `inputSchema` y toca las 21 funciones.
- Middleware público de `Server.middleware`: solo ve el resultado ya convertido a texto y obligaría a interpretar el mensaje de Pydantic.
- Reemplazar el manejador de `tools/call` con `add_request_handler`: exige acceder a `_lowlevel_server` y reconstruir el `Context`, más acoplamiento que sobrescribir `call_tool`.
