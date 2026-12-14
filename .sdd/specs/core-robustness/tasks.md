# Implementation Plan: Robustez del núcleo

## Overview

Orden obligatorio: primero los errores del procesador, después las transacciones por caso de uso y al final el transporte `stdio`. Cada bloque empieza con una prueba de regresión que falla antes del cambio. Las referencias de código son de `feat/spec-012-mcp-foundation-fixes` (`062dade`).

## Tasks

- [x] 1. Errores del procesador: prueba de regresión
  - [x] 1.1 En `tests/integration/test_event_processor.py`, forzar `RuntimeError` en `get_applicable_rules` y procesar dos veces el mismo `event_id`. Hoy: `ERROR` reintentable y luego `DUPLICATE`. Esperado: `ERROR` / `PROCESSING_ERROR` reintentable ambas veces.
  - [x] 1.2 Repetir por CLI en `tests/integration/test_cli.py`. Hoy: salida 51 y luego 0. Esperado: 51 y 51, con un mensaje en `stderr` que incluya el `event_id`.
  - [x] 1.3 Confirmar que la prueba existente de duplicado de un evento `PROCESSED` (`test_event_result_survives_container_restart`) sigue pasando.
  - _Requerimiento: Requirement 1, Requirement 4_
  - _Capa: QA_
  - _Depende de: ninguno_

- [x] 2. Errores del procesador: implementación
  - [x] 2.1 En `process` (`event_processor.py:59-81`), registrar con `logger.exception` el `event_id` y el tipo de evento, sin payload.
  - [x] 2.2 No guardar en `EventRepository` los resultados `ERROR` reintentables; conservar la auditoría del intento (`_persist`, líneas 303-324).
  - [x] 2.3 Comprobar que el CLI escribe ese log en `stderr` y no en `stdout`.
  - _Requerimiento: Requirement 1, Requirement 4_
  - _Capa: Aplicación_
  - _Depende de: 1_

- [x] 3. Transacciones: prueba de regresión
  - [x] 3.1 Por MCP, llamar a `customize_sdlc_workflow` con un gate sin `name`. Hoy: `INTERNAL_ERROR` y un workflow `DRAFT` derivado huérfano con su etapa. Esperado: sin filas nuevas en `TFLUJOSDLC`, `TETAPASDLC` ni `TGATESDLC`.
  - [x] 3.2 Prueba de la unidad de trabajo: dos escrituras y una excepción intermedia revierten ambas; sin excepción se confirman; una lectura dentro de la transacción ve lo escrito.
  - _Requerimiento: Requirement 2, Requirement 5_
  - _Capa: QA_
  - _Depende de: 2_

- [x] 4. Transacciones: unidad de trabajo
  - [x] 4.1 Puerto `UnitOfWork` en `domain/ports/unit_of_work.py`.
  - [x] 4.2 `SqlAlchemyUnitOfWork` y sesión ambiente con `ContextVar` en `infrastructure/database/db.py`; `session_scope` reutiliza la sesión ambiente y hace `flush` sin confirmar.
  - [x] 4.3 Inyectarla desde `infrastructure/container.py` en `WorkflowService`, `SdlcService` y `SdlcEventProcessor` (opcional, con unidad nula por defecto).
  - _Requerimiento: Requirement 2, Requirement 5_
  - _Capa: Dominio / Infraestructura_
  - _Depende de: 3_

- [x] 5. Transacciones: aplicar a los casos de uso
  - [x] 5.1 `WorkflowService.customize`.
  - [x] 5.2 `SdlcEventProcessor.process` (abarca `_dispatch` y `_persist`).
  - [x] 5.3 `SdlcService.evaluate_gate`, `register_evidence` y `verify_evidence`.
  - [x] 5.4 `WorkflowInitializer.install` en el arranque.
  - _Requerimiento: Requirement 2, Requirement 5_
  - _Capa: Aplicación / Infraestructura_
  - _Depende de: 4_

- [x] 6. Validación previa de `customize_sdlc_workflow` (D-26)
  - [x] 6.1 Prueba: gate sin `name` devuelve `INVALID_ARGUMENT` con el campo y la posición.
  - [x] 6.2 Validar `code` y `name` de etapas y gates, y `gate_code`, `code` y `reason` de excepciones antes de la primera escritura.
  - _Requerimiento: Requirement 6_
  - _Capa: Aplicación / MCP_
  - _Depende de: 5_

- [x] 7. Transporte `stdio`: prueba de regresión sobre el punto de entrada real
  - [x] 7.1 Adaptar `tests/integration/test_mcp_official_stdio.py` para lanzar `python -m sdlc_manager` con una herramienta `noisy` que hace `print()`, y comprobar que todas las líneas de `stdout` son JSON-RPC, también con `SDLC_MANAGER_AUTO_MIGRATE=true`.
  - _Requerimiento: Requirement 3_
  - _Capa: QA_
  - _Depende de: 6_

- [x] 8. Transporte `stdio`: cambio al oficial
  - [x] 8.1 `mcp/server.py:321` llama a `server.run(transport="stdio")`; quitar el import de la línea 35.
  - [x] 8.2 Borrar `mcp/stdio_transport.py` y actualizar las menciones en README y docs.
  - _Requerimiento: Requirement 3_
  - _Capa: MCP_
  - _Depende de: 7_

- [x] 9. Validación manual en Kiro Crew (D-09)
  - [x] 9.1 Registrar SDLC-Manager con el transporte oficial en la configuración global de MCP de Kiro Crew.
  - [x] 9.2 Ejecutar `health_check`, una herramienta con error de dominio y `process_sdlc_event`; anotar resultado y versión de Crew.
    - Resultado (2026-12-13, Kiro Crew 0.15.0): `health_check`, `list_policies`, `get_sdlc_workflow`, `create_project`, `create_sprint`, `create_user_story`, `analyze_user_story`, `get_applicable_rules`, `get_applicable_practices`, `evaluate_gate`, `register_evidence` y `verify_evidence` respondieron OK en menos de 1 s, sin cuelgues; el error de argumentos llegó como JSON `INVALID_ARGUMENT` tras la corrección 9.4-9.6. `process_sdlc_event` no se ejecutó en Crew; queda cubierto por las pruebas de integración.
  - [x] 9.3 Con resultado correcto, marcar D-09 como aceptada en `docs/vision.md`, sección 7. Si falla, documentar la causa y conservar el transporte propio con una prueba que lo reproduzca.
  - _Requerimiento: Requirement 3_
  - _Capa: Integración / QA_
  - _Depende de: 8_

- [x] 9.4 Hallazgo en la validación manual en Kiro Crew: `create_sprint` con `project_id: "abc"` devolvió texto plano de Pydantic, no el JSON de D-10.
  - [x] 9.5 Confirmar la causa en el SDK 2.3.0 (validación previa a la función) y endurecer la prueba de protocolo para exigir el JSON.
  - [x] 9.6 `StructuredErrorMCPServer.call_tool`: todo error de validación de argumentos de las 21 herramientas responde `INVALID_ARGUMENT`, `retryable: false` y un mensaje con campo y motivo.
  - _Requerimiento: D-10 (Requirement de errores estructurados de SPEC-012)_
  - _Capa: MCP / QA_
  - _Depende de: 9.2_

- [x] 10. Validar y cerrar
  - `uv run pytest`, `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy src`; evidencia en `.sdd/audit/`.
  - _Requerimiento: Requirement 1, Requirement 2, Requirement 3_
  - _Capa: QA_
  - _Depende de: 9_

## Notes

- La PR #29 (SDD) y la PR #30 (SPEC-012) ya están fusionadas en `main` (`d71b0f2`).
- D-10, D-25 y D-26 quedaron aceptadas por Jorge el 2026-12-10. D-09 quedó aceptada el 2026-12-13 tras la validación manual en Kiro Crew (tarea 9, `docs/vision.md`, sección 7).
- No se cambia el esquema SQLite ni se agregan herramientas.
- No se crea ADR: la decisión de transporte es D-09 y el límite transaccional es un detalle de diseño de esta spec, sin cambio de tecnología.

## Task Dependency Graph

```json
{
  "waves": [
    {"id": 0, "tasks": ["1"]},
    {"id": 1, "tasks": ["2"]},
    {"id": 2, "tasks": ["3"]},
    {"id": 3, "tasks": ["4"]},
    {"id": 4, "tasks": ["5"]},
    {"id": 5, "tasks": ["6"]},
    {"id": 6, "tasks": ["7"]},
    {"id": 7, "tasks": ["8"]},
    {"id": 8, "tasks": ["9"]},
    {"id": 9, "tasks": ["10"]}
  ]
}
```
