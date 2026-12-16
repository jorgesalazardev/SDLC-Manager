# Implementation Plan: Contexto de tarea

## Tasks

- [x] 1. Esquemas de entrada y salida
  - `TaskContextInput` y `TaskContext` con Pydantic estricto y validación de rutas (`application/task_context_schemas.py`; `check_relative_paths` compartido con `SdlcEvent`).
  - _Requerimiento: Requirement 3_
  - _Capa: Aplicación_
  - _Depende de: ninguno_

- [x] 2. `TaskContextComposer`
  - [x] 2.1 Reglas, prácticas, experiencias y gates reutilizando servicios existentes.
  - [x] 2.2 Perfil, steerings y skills con el selector de SPEC-013 (más `terms` para `auto`).
  - [x] 2.3 Prioridad, presupuesto, `omitted` y `warnings`.
  - _Requerimiento: Requirement 1, Requirement 2, Requirement 4_
  - _Capa: Aplicación_
  - _Depende de: 1_

- [x] 3. Herramienta MCP `get_task_context` y comando `sdlc-manager context`
  - Formato `json` y `hook`; resolución de proyecto desde `.sdlc-manager/config.json`.
  - _Requerimiento: Requirement 1, Requirement 5_
  - _Capa: MCP / CLI_
  - _Depende de: 2_

- [x] 4. Documentar y validar
  - `docs/mcp-tools.md`, README, `docs/vision.md` (D-17 a D-19, D-44 a D-48), auditoría `.sdd/audit/2026-12-16-task-context.md`; pruebas de paridad, aislamiento y determinismo; `pytest`, `ruff`, `mypy src` en 3.12 y 3.14.
  - _Requerimiento: Requirement 2, Requirement 4_
  - _Capa: Docs / QA_
  - _Depende de: 3_

- [ ] 5. Validación en clientes reales
  - Probar `get_task_context` y `context --format hook` en Kiro Crew y Codex (SPEC-015) y ajustar D-19 y D-44.
  - _Requerimiento: Requirement 4, Requirement 5_
  - _Capa: QA_
  - _Depende de: 4_

## Notes

- Depende de SPEC-012 (evento canónico) y SPEC-013 (catálogo).
- No se agregan tablas ni migraciones.
- Incluye los arreglos de los 5 code smells de SonarCloud del PR #35 (SPEC-013), sin cambio de comportamiento.

## Task Dependency Graph

```json
{
  "waves": [
    {"id": 0, "tasks": ["1"]},
    {"id": 1, "tasks": ["2"]},
    {"id": 2, "tasks": ["3"]},
    {"id": 3, "tasks": ["4"]},
    {"id": 4, "tasks": ["5"]}
  ]
}
```
