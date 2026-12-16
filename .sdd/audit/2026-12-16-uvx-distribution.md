# Evidencia de validación local de SPEC-017 (distribución con uvx)

## Alcance

Tareas 1 a 7 de SPEC-017 en la rama `feat/spec-017-uvx-distribution`, sobre `main` `a8064f3`. La tarea 8 (Kiro Crew) la ejecuta Jorge tras el merge y la etiqueta (D-27). Entorno: Linux, uv 0.13.8, Python 3.12.

## Validación local (2026-12-16)

| Comando | Resultado |
|---|---|
| `uv run pytest -q` | 250 passed, 2 skipped (Docker y distribución, opcionales) |
| `SDLC_MANAGER_RUN_DIST_TESTS=1 uv run pytest tests/integration/test_distribution_uvx.py` | 1 passed |
| `uv run ruff check .` / `uv run ruff format --check .` | Sin hallazgos |
| `uv run mypy src` | Sin errores en 48 archivos |
| `uv lock --check` | Sin cambios de dependencias |
| Cobertura de líneas nuevas o cambiadas en `src/` (diff contra `main`, `coverage.xml`) | 196/197 (99,5 %); la línea sin cubrir es la rama del hook heredado de Claude Code |

## Reproducciones antes y después

| Caso | `main` `a8064f3` | SPEC-017 |
|---|---|---|
| `uv build`: contenido del wheel | `knowledge/` y `migrations/` en la raíz de `site-packages`; sin `alembic.ini` | Recursos en `sdlc_manager/_resources/`; raíz solo con `sdlc_manager` e `integrations` |
| `uvx --from <wheel> sdlc-manager` desde un directorio vacío con `HOME` temporal | `FileNotFoundError: .../site-packages/alembic.ini doesn't exist` | `initialize` OK, 21 herramientas, `health_check` con 3 políticas, `create_project` OK; base en `$HOME/.local/share/sdlc-manager/sdlc_manager.db` (carpeta `0700`); el directorio de trabajo queda vacío |
| `uvx --from git+file://<repo>@feat/spec-017-uvx-distribution sdlc-manager integrations install kiro claude-code` | No aplica (falla al arrancar) | Escribe `$HOME/.kiro/settings/mcp.json` y `.mcp.json` con `/usr/local/bin/uvx --from git+file://...@feat/spec-017-uvx-distribution sdlc-manager`; el handshake con ese comando exacto desde `/` lista 21 herramientas y crea un proyecto |
| Hook de Kiro instalado (`uvx ... sdlc-manager hook kiro`) | No aplica | Responde JSON por `stdout` (sin `project_id`: `INVALID_EVENT`, código 40, comportamiento esperado) |
| Tiempo de arranque de `uvx` con caché (CLI `integrations list`) | No aplica | Unos 1,1 s, igual desde git que desde el wheel |

## Revisión independiente

Un revisor con contexto fresco leyó el diff completo: sin hallazgos altos. Se corrigieron: hooks de Claude Code que no se actualizaban al reinstalar, `disabled` que se reactivaba en Kiro, paso de migraciones del CI sin `SDLC_MANAGER_DATABASE_URL`, `SDLC_MANAGER_DATA_DIR` vacío o relativo, usuario `git@` de SSH, `subdirectory` de PEP 610, `USERPROFILE` en el aislamiento de pruebas y un diagrama desactualizado. Quedan como riesgos documentados: reglas de `<proyecto>/knowledge/rules`, comandos de hooks en Windows y tokens en la query de la URL.

## Pendiente

- Validación en Kiro Crew (tarea 8) y decisiones D-27 a D-32.
