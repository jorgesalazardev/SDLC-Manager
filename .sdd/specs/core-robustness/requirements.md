# Requirements Document

## Introduction

SPEC-016 corrige tres riesgos de robustez del núcleo, verificados ejecutando el código de la rama `feat/spec-012-mcp-foundation-fixes` (commit `062dade`, 2026-12-10):

1. **Errores tragados en el procesador de eventos.** `except Exception` en `application/services/event_processor.py:71` construye un resultado `ERROR` / `PROCESSING_ERROR` reintentable sin registrar nada, y la línea 80 lo persiste con `_persist` (`event_processor.py:303-311`). Al reintentar el mismo `event_id`, la comprobación de duplicados (`event_processor.py:46-57`) devuelve `DUPLICATE`. Reproducido: primera llamada `ERROR PROCESSING_ERROR retryable=True`; segunda llamada `DUPLICATE PROCESSING_ERROR`. El CLI traduce el primero a salida 51 y el segundo a 0 (`cli.py:282-296`), así que el fallo queda tapado.
2. **Sin límite de transacción por caso de uso.** Cada llamada a un repositorio abre y confirma su propia sesión (`infrastructure/database/db.py:43-53`, `session_scope`). `customize_sdlc_workflow` guarda el workflow derivado (`application/services/workflow_service.py:106`) y sus etapas antes de leer `gate_data["name"]` (`workflow_service.py:138`). Reproducido con un gate sin `name`: la herramienta responde `isError=true` con `INTERNAL_ERROR` y en `TFLUJOSDLC` queda un workflow `DRAFT` derivado con su etapa en `TETAPASDLC`; el proyecto conserva el workflow original.
3. **Transporte `stdio` propio.** `mcp/stdio_transport.py:72` usa la API privada `server._lowlevel_server` y escribe en `sys.stdout` (líneas 30-33). `tests/integration/test_mcp_official_stdio.py` ya demuestra que `MCPServer.run("stdio")` completa el apretón de manos, lista las herramientas, desvía a `stderr` un `print()` hecho dentro de una herramienta y cierra limpio con EOF.

Esta spec no agrega funcionalidad de producto ni cambia el esquema SQLite. Las referencias de línea corresponden a `feat/spec-012-mcp-foundation-fixes`; en `main` algunas difieren en pocas líneas.

Dependencias: la PR #29 (SDD de SPEC-011 a SPEC-015) y la PR #30 (SPEC-012, códigos `POLICY_EVALUATION_ERROR` e `INTERNAL_ERROR` y formato de error) ya están fusionadas en `main` (`d71b0f2`).

## Requisitos confirmados

Jorge pidió registrar esta spec el 2026-12-10 para los tres riesgos. El alcance de cada uno es el siguiente; las reglas exactas están en **Requisitos aceptados después del borrador**.

### Requirement 1: Los errores del procesador de eventos no se ocultan

**User Story:** Como desarrollador que integra hooks y CLI, quiero que un fallo interno del procesador deje rastro y se pueda reintentar, para no confundir un error con un evento ya procesado.

#### Acceptance Criteria

1. WHEN `SdlcEventProcessor` captura una excepción no prevista durante el procesamiento, THE Event_Processor SHALL registrar en `stderr` un mensaje con `event_id`, tipo de evento y la traza de la excepción.
2. WHEN el procesamiento termina en `ERROR` reintentable, THE Event_Processor SHALL NOT registrar el evento en `EventRepository` como evento procesado.
3. WHEN se reenvía un `event_id` cuyo procesamiento anterior terminó en `ERROR` reintentable, THE Event_Processor SHALL volver a procesar el evento y SHALL NOT devolver `DUPLICATE`.
4. THE Event_Processor SHALL conservar la idempotencia de los resultados definitivos: un evento `PROCESSED` reenviado sigue devolviendo `DUPLICATE`.
5. THE Event_Processor SHALL NOT incluir el contenido del payload del evento en el log, solo identificadores y tipo de evento.

### Requirement 2: Una transacción por caso de uso

**User Story:** Como mantenedor, quiero que un caso de uso que falla a mitad no deje datos parciales, para que la base SQLite no acumule workflows o registros huérfanos.

#### Acceptance Criteria

1. WHEN un caso de uso escribe en más de una operación de repositorio y alguna falla, THE Persistence SHALL revertir todas las escrituras de ese caso de uso.
2. IF `customize_sdlc_workflow` falla por un gate sin `name` u otro dato inválido, THEN THE Sdlc_Manager SHALL NOT dejar workflows `DRAFT`, etapas, gates ni excepciones nuevos en la base.
3. THE Persistence SHALL confirmar la transacción solo cuando el caso de uso termina sin excepción.
4. THE Sdlc_Manager SHALL implementar el límite de transacción sin frameworks nuevos, con un gestor de contexto en `infrastructure` inyectado desde `infrastructure/container.py`.
5. WHEN no hay una transacción de caso de uso activa, THE Repositories SHALL conservar su comportamiento actual (una sesión por llamada).

### Requirement 3: Transporte `stdio` oficial (D-09)

**User Story:** Como mantenedor, quiero usar el transporte `stdio` del SDK oficial, para no depender de una API privada ni arriesgar que una escritura accidental a `stdout` rompa el protocolo.

#### Acceptance Criteria

1. WHEN D-09 quede aceptada, THE Mcp_Server SHALL iniciar el transporte con `MCPServer.run(transport="stdio")`.
2. WHEN se adopte el transporte oficial, THE Sdlc_Manager SHALL eliminar `mcp/stdio_transport.py` y sus importaciones.
3. WHEN una herramienta escribe en `stdout` con `print()`, THE Mcp_Server SHALL seguir respondiendo mensajes JSON-RPC válidos por `stdout`, con el servidor de producción como proceso.
4. THE Sdlc_Manager SHALL reservar `stdout` para el protocolo y `stderr` para logs, también durante el arranque y las migraciones.
5. THE Sdlc_Manager SHALL validar el transporte oficial en Kiro Crew antes de cerrar D-09 (tarea manual).

## Requisitos aceptados después del borrador

R4 y R6 eran propuestas y Jorge las aceptó el 2026-12-10 (D-25 y D-26). R5 es el diseño técnico que implementa R2.

### Requirement 4: Regla de persistencia de eventos con error [ACEPTADA, D-25, 2026-12-10]

Regla: la idempotencia guarda solo **resultados definitivos**. Un resultado es definitivo si repetir el mismo evento no cambiaría la respuesta sin intervención: `PROCESSED`, `REJECTED`, `UNSUPPORTED` y `ERROR` no reintentable (`APPLICATION_ERROR`). Un `ERROR` reintentable (`PROCESSING_ERROR`) es, por definición, transitorio: guardarlo convierte un fallo pasajero en un fallo permanente disfrazado de duplicado.

#### Acceptance Criteria

1. WHEN el resultado es `ERROR` con `retryable=True`, THE Event_Processor SHALL omitir `events.save` y conservar la entrada de auditoría (`audits.save`) del intento fallido, que no participa en la detección de duplicados.
2. WHEN el resultado es `ERROR` con `retryable=False` (`ApplicationError`, `event_processor.py:63-70`), THE Event_Processor SHALL persistirlo como hoy, porque reintentarlo daría el mismo resultado.
3. THE Cli SHALL devolver 51 (`ERROR_RETRYABLE`) en cada intento fallido reintentable, nunca 0 por `DUPLICATE`.
4. THE Sdlc_Manager SHALL NOT agregar un contador de reintentos ni una cola: el reintento lo decide quien envía el evento.

### Requirement 5: Unidad de trabajo con sesión ambiente [DISEÑO ADOPTADO]

#### Acceptance Criteria

1. THE Domain SHALL definir el puerto `UnitOfWork` (`domain/ports/unit_of_work.py`) como un gestor de contexto sin tipos de SQLAlchemy.
2. THE Infrastructure SHALL implementar `SqlAlchemyUnitOfWork` en `infrastructure/database/db.py`: abre una `Session`, la publica en un `ContextVar` y al salir confirma si no hubo excepción o revierte si la hubo.
3. WHEN `session_scope` encuentra una sesión ambiente, THE session_scope SHALL reutilizarla y hacer `flush` al salir, sin confirmar ni cerrar; sin sesión ambiente, SHALL comportarse como hoy.
4. THE Container SHALL crear una sola instancia de `SqlAlchemyUnitOfWork` y pasarla a `WorkflowService`, `SdlcService` y `SdlcEventProcessor`.
5. THE Use_Cases SHALL abrir la unidad de trabajo en el método público del caso de uso, no en MCP ni en el CLI, para que todos los caminos de entrada compartan el mismo límite.

### Requirement 6: Validación previa de `customize_sdlc_workflow` [ACEPTADA, D-26, 2026-12-10]

Complementa el Requirement 2: la transacción evita datos parciales, y la validación previa devuelve un error útil en vez de `INTERNAL_ERROR`.

#### Acceptance Criteria

1. WHEN una etapa o un gate personalizado no trae `code` o `name`, o una excepción no trae `gate_code`, `code` o `reason`, THE Workflow_Service SHALL responder `INVALID_ARGUMENT` con el campo que falta y su posición, antes de la primera escritura.
2. THE Error_Response SHALL NOT incluir valores rechazados ni rutas internas.

## Decisiones pendientes

| ID | Decisión | Estado | Nota |
|---|---|---|---|
| D-09 | Retirar el transporte `stdio` propio | Aceptada (2026-12-13) | Jorge quiere probarlo primero en Kiro Crew. SPEC-012 dejó la evaluación y la prueba de evidencia; SPEC-016 ejecuta el retiro después de la validación manual (tarea 9). |
| D-10 | Formato del error MCP | **Aceptada** (Jorge, 2026-12-10) | Resultado `isError` con JSON `{"error_code", "message", "retryable"}`. Se registra en `docs/vision.md`, sección 7. |
| D-25 | Qué resultados del procesador se consideran definitivos para la idempotencia | **Aceptada** (Jorge, 2026-12-10) | Todos menos `ERROR` reintentable (Requirement 4). |
| D-26 | Error para datos inválidos en `customize_sdlc_workflow` | **Aceptada** (Jorge, 2026-12-10) | `INVALID_ARGUMENT` antes de escribir (Requirement 6). Antes salía `INTERNAL_ERROR` por `KeyError`. |

## Fuera De Alcance Inicial

- Cambios de esquema SQLite o migraciones.
- Reintentos automáticos, colas o backoff.
- Dividir `SdlcService` o el instalador de integraciones.
- HTTP, autenticación y concurrencia entre procesos.
- Unificar los ADR duplicados de `docs/adr/` y `.sdd/adrs/`.
