# Requirements Document

## Introduction

Antes de agregar el catálogo y `get_task_context` hay que corregir tres fallas verificadas (evidencia en [`docs/vision.md`](../../../docs/vision.md), sección 2): el nombre del evento de archivo, los errores de dominio que llegan al cliente MCP sin información y un transporte `stdio` que usa un atributo privado del SDK. Esta spec no agrega funcionalidad de producto.

## Requisitos confirmados

### Requirement 1: Un solo comportamiento por nombre de evento

**User Story:** Como cliente MCP, quiero obtener las mismas reglas por cualquier camino de entrada, para no recibir cero reglas por usar el nombre equivocado.

#### Acceptance Criteria

1. WHEN `get_applicable_rules` recibe `file_changed` o `file_change`, THE Sdlc_Manager SHALL devolver las mismas reglas.
2. THE Sdlc_Manager SHALL devolver las mismas reglas desde `get_applicable_rules`, `get_applicable_practices`, `process_sdlc_event` y el CLI para el mismo contexto.
3. THE Sdlc_Manager SHALL usar `file_changed` como nombre canónico y aceptar `file_change` como alias obsoleto (D-01, aceptada por Jorge el 2026-12-08).
4. THE Sdlc_Manager SHALL documentar el nombre canónico en README, `docs/mcp-tools.md` y `docs/policy-engine.md`.

### Requirement 2: Errores de dominio legibles

**User Story:** Como agente, quiero saber por qué falló una herramienta, para corregir la llamada en lugar de reintentarla a ciegas.

#### Acceptance Criteria

1. WHEN una herramienta lanza un error de dominio, THE Mcp_Server SHALL devolver `is_error=True` con un código estable, un mensaje en español y `retryable`.
2. THE Mcp_Server SHALL NOT incluir trazas, rutas internas ni valores rechazados.
3. IF ocurre una excepción no prevista, THEN THE Mcp_Server SHALL devolver un error genérico con código `INTERNAL_ERROR` y registrar la traza solo en `stderr`.

### Requirement 3: Transporte local

#### Acceptance Criteria

1. THE Sdlc_Manager SHALL mantener `stdio` como único transporte; HTTP y autenticación quedan fuera de alcance (D-02, aceptada por Jorge el 2026-12-08).

## Propuestas

### Requirement 4: Normalizador único [PROPUESTA]

#### Acceptance Criteria

1. THE Domain SHALL exponer `normalize_event_name(name: str) -> str` con la tabla cerrada `{"file_change": "file_changed"}`.
2. THE Policy_Loader SHALL normalizar `trigger.event` de las reglas YAML al cargar.
3. WHEN se usa un alias, THE Sdlc_Manager SHALL registrar una advertencia de obsolescencia en `stderr`.
4. THE Sdlc_Manager SHALL eliminar las tres traducciones sueltas (`mcp/server.py:205`, `event_processor.py:267-269`, `sdlc_service.py:551-556`) y migrar `knowledge/rules` al nombre canónico.

### Requirement 5: Errores con código [PROPUESTA]

#### Acceptance Criteria

1. THE Domain SHALL definir `SdlcError(code, message, retryable=False)` y los errores actuales lo extienden sin perder `ValueError` como base.
2. THE Mcp_Server SHALL traducir `SdlcError` a `ToolError` con texto JSON `{"error_code", "message", "retryable"}` en un único decorador o middleware.
3. THE Cli SHALL reutilizar los mismos códigos.

### Requirement 6: Transporte `stdio` oficial [PROPUESTA]

#### Acceptance Criteria

1. WHEN las pruebas de protocolo por `stdio` pasen con `MCPServer.run(transport="stdio")`, THE Sdlc_Manager SHALL retirar `mcp/stdio_transport.py`.
2. IF el transporte propio resuelve un problema real, THEN THE Sdlc_Manager SHALL documentarlo y conservarlo con una prueba que lo reproduzca.
3. THE Sdlc_Manager SHALL reservar `stdout` para el protocolo y `stderr` para logs.

## Decisiones pendientes

D-09 (retirar el transporte propio; sigue pendiente y se ejecuta en SPEC-016) y D-10 (formato del error; aceptada por Jorge el 2026-12-10). Ver `docs/vision.md`, sección 7.

## Fuera De Alcance Inicial

- Dividir `SdlcService` (593 líneas) o el instalador (1.045 líneas).
- HTTP, autenticación y cambios de esquema SQLite.
