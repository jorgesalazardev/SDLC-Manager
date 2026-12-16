# Implementation Plan: Catálogo de perfil, steerings y skills

## Overview

Implementada el 2026-12-16 en `feat/spec-013-catalog` sobre SPEC-017 (`main` `090bf1e`). Evidencia: `.sdd/audit/2026-12-16-catalog.md`. Las propuestas que la implementación tuvo que concretar quedan como D-34 a D-38 (`docs/vision.md`, sección 7) hasta que Jorge las acepte. Tras su revisión, Jorge decidió D-33 (cambiada) y D-39 a D-42 (tarea 8).

## Tasks

- [x] 1. Modelos de dominio y esquemas
  - `StackProfile`, `Steering`, `Skill`, `Realm`, `InclusionMode` con Pydantic estricto.
  - Hecho: `domain/catalog.py` (modelos inmutables, `extra="forbid"`; estado del skill en `metadata.status`, D-33).
  - _Requerimiento: Requirement 1, Requirement 2, Requirement 3_
  - _Capa: Dominio_
  - _Depende de: ninguno_

- [x] 2. Cargador y validación del catálogo
  - `catalog.yaml`, perfiles, steerings y skills; límites; errores por archivo; protección contra salidas de la raíz; `CATALOG_REALM_MIXED`.
  - Hecho: `infrastructure/catalog/loader.py`; `SDLC_MANAGER_CATALOG_PATHS` (vacío por defecto, D-37).
  - _Requerimiento: Requirement 4, Requirement 5_
  - _Capa: Infraestructura / Seguridad_
  - _Depende de: 1_

- [x] 3. Selector de steerings
  - Función pura con los cuatro modos y filtros `applies_to`.
  - Hecho: `engines/steering_selector.py` (`select`, `glob_matches`, `validate_glob`; D-34 y D-35). Antes en `infrastructure/catalog/matcher.py`.
  - _Requerimiento: Requirement 2_
  - _Capa: Aplicación_
  - _Depende de: 1_

- [x] 4. Recursos, plantillas y prompts MCP
  - `sdlc://catalog`, `sdlc://profiles/{id}`, `sdlc://steerings/{id}` y un prompt por skill, con pruebas de protocolo.
  - Hecho: `mcp/resources.py` y `mcp/prompts.py`; error de recurso inexistente según D-36.
  - _Requerimiento: Requirement 6_
  - _Capa: MCP_
  - _Depende de: 2_

- [x] 5. CLI `catalog validate` y `catalog bind`
  - Hecho: `cli.py` y `infrastructure/catalog/binding.py` (formato de vinculación D-38).
  - _Requerimiento: Requirement 7_
  - _Capa: CLI_
  - _Depende de: 2_

- [x] 6. Catálogo de ejemplo y documentación
  - `knowledge/catalog-demo/` ficticio; front matter en `.sdd/skills/validacion-sdd`; `docs/mcp-tools.md`.
  - Hecho: el catálogo de ejemplo viaja en el wheel con `knowledge/` (SPEC-017).
  - _Requerimiento: Requirement 5, Requirement 8_
  - _Capa: Docs_
  - _Depende de: 4, 5_

- [x] 7. Validar
  - `uv run pytest`, `ruff`, `mypy src`; pruebas de aislamiento y protocolo.
  - Hecho: ver la evidencia en `.sdd/audit/2026-12-16-catalog.md`. Falta la validación en un cliente real (SPEC-015).
  - _Requerimiento: Requirement 4, Requirement 6_
  - _Capa: QA_
  - _Depende de: 3, 6_

- [x] 8. Correcciones de la revisión de Jorge (2026-12-16)
  - Base por ámbito con marca atómica antes de migrar (D-39, D-42): `realm_guard.py`, migración `0005_storage_realm`, `build_container(migrate=...)`, `migrations/env.py`, `__main__.py` y CLI de eventos.
  - Carga en dos fases (D-41) y rutas absolutas, `builtin:` y `project:` (D-40).
  - D-33 cambiada: solo `approved` se publica; el skill de ejemplo declara `metadata.status: approved`.
  - Presupuesto del glob durante la expansión, claves YAML duplicadas, `bind` con archivo no UTF-8, selector en `engines/` y catálogo inmutable.
  - Pruebas: `tests/integration/test_catalog_security.py` (criterio de aprobación) y `tests/unit/test_storage_realm.py`.
  - _Requerimiento: Requirement 4, Requirement 5, Requirement 6, Requirement 7_
  - _Capa: Seguridad / Infraestructura_
  - _Depende de: 7_

- [x] 9. Tercera revisión de Jorge (2026-12-16)
  - D-43: campos de catálogo y ámbito fuera del `.env` del proyecto salvo opt-in del entorno; pruebas de arranque real desde dos proyectos, una con subproceso.
  - `catalog bind --project-root` resuelve `project:` contra el proyecto destino.
  - Segundo `<<` en un mapa: `DUPLICATE_KEY`.
  - Docker: `SDLC_MANAGER_DATA_DIR=/app/data` en lugar de la URL completa.
  - Tabla de marca existente sin marca válida: rechazo sin escribir.

## Notes

- D-03 y D-08 están aceptadas (`docs/vision.md`, sección 7).
- No se agregan herramientas MCP. El esquema SQLite solo suma `TAMBITOALMACEN` (marca de ámbito, D-39).

## Task Dependency Graph

```json
{
  "waves": [
    {"id": 0, "tasks": ["1"]},
    {"id": 1, "tasks": ["2", "3"]},
    {"id": 2, "tasks": ["4", "5"]},
    {"id": 3, "tasks": ["6"]},
    {"id": 4, "tasks": ["7"]},
    {"id": 5, "tasks": ["8"]}
  ]
}
```
