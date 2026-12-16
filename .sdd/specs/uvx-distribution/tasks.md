# Implementation Plan: Distribución con uvx

## Overview

Rama sugerida: `feat/spec-017-uvx-distribution`, sobre `main` `a8064f3`. Cada bloque empieza por una prueba que falla en `main`.

## Tasks

- [x] 1. Reproducir el fallo del wheel
  - [x] 1.1 `uv build` y `uvx --from <wheel> sdlc-manager` desde un directorio vacío con `HOME` temporal: falla con `alembic.ini doesn't exist`.
  - _Requerimiento: Requirement 1_
  - _Capa: QA_
  - _Depende de: ninguno_

- [x] 2. Recursos dentro del paquete
  - [x] 2.1 `force-include` a `sdlc_manager/_resources/`.
  - [x] 2.2 `resources.py` con `resource_root`, `integrations_root` y `checkout_root`.
  - [x] 2.3 `run_migrations` sin `alembic.ini` y sin `<proyecto>/migrations`; `env.py` toma la URL de `Settings`.
  - _Requerimiento: Requirement 1_
  - _Capa: Infraestructura_
  - _Depende de: 1_

- [x] 3. Base en el directorio de datos del usuario
  - [x] 3.1 `user_data_dir` por plataforma; `SDLC_MANAGER_DATA_DIR`; `database_url` vacío por defecto.
  - [x] 3.2 `ensure_sqlite_directory` con `0700`, usado por el motor y las migraciones.
  - _Requerimiento: Requirement 2_
  - _Capa: Configuración / Infraestructura_
  - _Depende de: 2_

- [x] 4. Lanzador del instalador
  - [x] 4.1 `launcher.py`: `runtime_command`, `install_source` (PEP 610), `strip_credentials`, `is_managed_launcher`.
  - [x] 4.2 Kiro: MCP global, advertencias de proyecto y de Crew, desinstalación por ámbito.
  - [x] 4.3 Plantilla MCP del plugin de Codex con el lanzador real.
  - [x] 4.4 Actualización de entradas de otra versión conservando claves ajenas (propuesta, Requirement 5).
  - _Requerimiento: Requirement 3, Requirement 5, Requirement 6_
  - _Capa: Infraestructura / Integración_
  - _Depende de: 3_

- [x] 5. Pruebas en proceso y aislamiento
  - [x] 5.1 `tests/conftest.py` aísla `HOME` y `XDG_DATA_HOME`.
  - [x] 5.2 `tests/unit/test_distribution.py` y `tests/integration/test_distribution_installer.py`.
  - [x] 5.3 Prueba opcional `tests/integration/test_distribution_uvx.py`.
  - _Requerimiento: Requirement 1 a Requirement 7_
  - _Capa: QA_
  - _Depende de: 4_

- [x] 6. Documentación
  - [x] 6.1 README: `uvx` como inicio rápido, datos locales, modo desarrollo, instalador.
  - [x] 6.2 `integrations/*/README.md` y `integrations/kiro/mcp.uvx.example.json`.
  - [x] 6.3 `.env.example` sin `./data`.
  - _Requerimiento: Requirement 4_
  - _Capa: Docs_
  - _Depende de: 5_

- [x] 7. Validar en local
  - `uv run pytest`, `ruff check`, `ruff format --check`, `mypy src`, `uv build`, `uvx` desde wheel y desde git, con evidencia en `.sdd/audit/2026-12-16-uvx-distribution.md`.
  - _Capa: QA_
  - _Depende de: 6_

- [ ] 8. Validación manual en Kiro Crew (Jorge)
  - [ ] 8.1 Tras el merge y la etiqueta (D-27), ejecutar `uvx --from git+https://github.com/jorgesalazardev/SDLC-Manager@v0.1.0 sdlc-manager integrations install kiro --project-root <proyecto> --project-id <uuid>`.
  - [ ] 8.2 En Crew: actualizar o eliminar la copia de `~/.kiro/crew/mcp.json` si el instalador lo advierte, reiniciar y comprobar **En línea** con 21 herramientas, `health_check` y `create_project`.
  - [ ] 8.3 Confirmar que la base nueva está en `~/.local/share/sdlc-manager/` y decidir D-28.
  - _Requerimiento: Requirement 3_
  - _Capa: Integración / QA_
  - _Depende de: 7_

- [ ] 9. Cerrar
  - Merge, etiqueta `v0.1.0` (D-27), marcar la spec `implemented` y registrar las decisiones aceptadas en `docs/vision.md`, sección 7.
  - _Depende de: 8_

## Notes

- Base: `main` `a8064f3` (SPEC-016 fusionada el 2026-12-14).
- Se crea ADR-0018 porque cambia la forma de distribución y la ubicación de los datos.
- No se publica nada ni se crean etiquetas desde esta rama.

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
    {"id": 8, "tasks": ["9"]}
  ]
}
```
