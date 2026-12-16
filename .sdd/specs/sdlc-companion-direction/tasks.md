# Implementation Plan: Dirección Companion (épica)

## Overview

La épica coordina SPEC-012 a SPEC-017. Sus tareas son de planificación; el código vive en las specs hijas.

## Tasks

- [ ] 1. Revisar la visión y los ADR 0013 a 0017
  - _Requerimiento: Requirement 1_
  - _Capa: Docs_
  - _Depende de: ninguno_

- [ ] 2. Ejecutar SPEC-012 (prerrequisitos técnicos)
  - _Requerimiento: Requirement 5_
  - _Capa: Aplicación / MCP_
  - _Depende de: 1_

- [ ] 2b. Ejecutar SPEC-016 (robustez del núcleo)
  - Orden propuesto: después de SPEC-012 y antes de SPEC-013.
  - _Requerimiento: Requirement 5_
  - _Capa: Aplicación / Infraestructura / MCP_
  - _Depende de: 2_

- [ ] 2c. Ejecutar SPEC-017 (distribución con `uvx`)
  - Orden aprobado por Jorge el 2026-12-14: después de SPEC-016 y antes de SPEC-013.
  - _Requerimiento: Requirement 5_
  - _Capa: Infraestructura / Integración / Docs_
  - _Depende de: 2b_

- [ ] 3. Ejecutar SPEC-013 (catálogo) y SPEC-014 (`get_task_context`)
  - SPEC-013 implementada el 2026-12-16 (rama `feat/spec-013-catalog`); SPEC-014 pendiente.
  - _Requerimiento: Requirement 1, Requirement 2, Requirement 4_
  - _Capa: Dominio / Aplicación / MCP_
  - _Depende de: 2c_

- [ ] 4. Ejecutar SPEC-015 para Kiro y validarlo en el trabajo
  - Usarlo en el día a día al menos una semana antes de continuar.
  - _Requerimiento: Requirement 3_
  - _Capa: Integración / QA_
  - _Depende de: 3_

- [ ] 5. Ejecutar SPEC-015 para Codex y validarlo
  - _Requerimiento: Requirement 3_
  - _Capa: Integración / QA_
  - _Depende de: 4_

- [ ] 6. Actualizar roadmap y matriz de capacidades
  - _Requerimiento: Requirement 3_
  - _Capa: Docs_
  - _Depende de: 5_

## Notes

- Decisiones aceptadas y pendientes: `docs/vision.md`, sección 7.
- No se agregan funcionalidades fuera de las specs hijas.
- No se incluye contenido de ninguna organización.
- `.sdd/traceability.yaml` se actualiza cuando cada spec hija pase a `implemented`.

## Task Dependency Graph

```json
{
  "waves": [
    {"id": 0, "tasks": ["1"]},
    {"id": 1, "tasks": ["2"]},
    {"id": 2, "tasks": ["2b"]},
    {"id": 3, "tasks": ["3"]},
    {"id": 4, "tasks": ["4"]},
    {"id": 5, "tasks": ["5"]},
    {"id": 6, "tasks": ["6"]}
  ]
}
```
