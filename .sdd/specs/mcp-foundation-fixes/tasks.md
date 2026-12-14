# Implementation Plan: Prerrequisitos técnicos del MCP

## Tasks

- [ ] 1. Implementar `normalize_event_name` y reemplazar las tres traducciones
  - [ ] 1.1 Normalizador en `domain/` y uso en el cargador de políticas.
  - [ ] 1.2 Uso en `get_applicable_rules`, `get_applicable_practices`, el procesador y `SdlcService`.
  - [ ] 1.3 Migrar `knowledge/rules` y la documentación a `file_changed`.
  - [ ] 1.4 Pruebas de paridad y de alias.
  - _Requerimiento: Requirement 1, Requirement 4_
  - _Capa: Dominio / Aplicación / MCP_
  - _Depende de: ninguno_

- [ ] 2. Introducir `SdlcError` y el mapeo MCP
  - [ ] 2.1 Definir `SdlcError` y adaptar los errores actuales.
  - [ ] 2.2 Decorador que traduzca a `ToolError` con texto JSON.
  - [ ] 2.3 Alinear códigos del CLI y documentarlos en `docs/mcp-tools.md`.
  - [ ] 2.4 Pruebas de protocolo.
  - _Requerimiento: Requirement 2, Requirement 5_
  - _Capa: Dominio / MCP_
  - _Depende de: ninguno_

- [ ] 3. Evaluar y, si procede, retirar el transporte `stdio` propio
  - Averiguar por qué se agregó (`bf2d902`) y probar con `MCPServer.run("stdio")`.
  - _Requerimiento: Requirement 6_
  - _Capa: MCP_
  - _Depende de: 2_

- [ ] 4. Validar
  - `uv run pytest`, `ruff`, `mypy src`; evidencia en `.sdd/audit/`.
  - _Requerimiento: Requirement 1, Requirement 2, Requirement 6_
  - _Capa: QA_
  - _Depende de: 1, 3_

## Notes

- D-01 y D-02 están aceptadas. D-10 quedó aceptada el 2026-12-10. D-09 sigue pendiente y se ejecuta en SPEC-016 (`docs/vision.md`, sección 7).
- No se cambia el esquema SQLite ni se agregan herramientas.

## Task Dependency Graph

```json
{
  "waves": [
    {"id": 0, "tasks": ["1", "2"]},
    {"id": 1, "tasks": ["3"]},
    {"id": 2, "tasks": ["4"]}
  ]
}
```
