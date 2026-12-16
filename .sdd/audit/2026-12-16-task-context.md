# Evidencia de validación local de SPEC-014 (contexto de tarea)

## Alcance

Rama `feat/spec-014-task-context` sobre `main` `1132cca` (PR #35, SPEC-013, fusionada). Incluye:

1. Los 5 code smells de SonarCloud del PR #35, sin cambio de comportamiento: `python:S5890` (`config.py`, atributo privado anotado sin `PrivateAttr`), `python:S1481` (`steering_selector._step`), `python:S3776` y `python:S3358` (`loader._check_unique_keys` dividido en `_check_mapping_keys` y `_child_path`) y `python:S5778` (`test_storage_realm.py`).
2. SPEC-014: herramienta MCP `get_task_context` (22 herramientas) y comando `sdlc-manager context --format json|hook`.

Entorno: Linux, uv, Python 3.12.16 y 3.14.10. Todo el contenido de prueba es ficticio.

## Validación local (2026-12-16)

| Comando | Python 3.12.16 | Python 3.14.10 |
|---|---|---|
| `pytest -q` | 436 passed, 2 skipped (Docker y distribución, opcionales) | 436 passed, 2 skipped |
| `ruff check .` / `ruff format --check .` | Sin hallazgos / 233 archivos | Sin hallazgos / 233 archivos |
| `mypy src` | Sin errores en 60 archivos | Sin errores en 60 archivos |
| `git diff --check` | Sin errores | Sin errores |
| `SDLC_MANAGER_RUN_DIST_TESTS=1 pytest tests/integration/test_distribution_uvx.py` | — | 1 passed (`tools/list`: 22) |
| Cobertura de líneas nuevas o cambiadas en `src/` frente a `origin/main` (pruebas en proceso, `COVERAGE_FILE` fuera del repo) | — | 550/550 (100 %) |

Pruebas nuevas: `tests/integration/test_task_context.py` (compositor con SQLite real), `tests/integration/test_task_context_mcp.py` (MCP en memoria y CLI en proceso) y `tests/unit/test_task_context_parts.py` (términos, selector, validación y render). Cubren: todas las piezas, pedidos y nombres desconocidos sin revelar borradores, skills solo por términos de la tarea, paridad con `get_applicable_rules` y `get_applicable_practices`, aislamiento entre proyectos y ámbitos (también vinculación sin `project_id`), experiencias limitadas y ordenadas, presupuesto con `omitted` y `BUDGET_EXCEEDED`, determinismo y base sin cambios (hash del archivo SQLite), `project_id` desde `.sdlc-manager/config.json`, fallos de motor y del catálogo como advertencias, resolución de fase y evento, ausencia de rutas, hook dentro del presupuesto con el resumen de advertencias conservado y errores del CLI 40, 50 y 51.

## Paquete construido con `uv build` y `uvx`

Desde un directorio vacío, con `HOME` temporal y `SDLC_MANAGER_CATALOG_PATHS=["builtin:catalog-demo"]`:

| Paso | Resultado |
|---|---|
| `context --phase development --project-id <uuid inexistente>` | `{"error_code": "PROJECT_NOT_FOUND", ...}`, salida 40 |
| `context --phase Mala` | `INVALID_ARGUMENT` (`phase: formato no permitido`), salida 40 |
| Proyecto creado y vinculado a `java-quarkus-gitlab`; `context --project-root . --phase development --file src/main/java/FooResource.java` | Salida 0; perfil vinculado; steerings `commit-messages` y `quarkus-rest-conventions`; gate `development_start`; sin advertencias |
| Lo mismo con `--format hook` | Salida 0; 559 caracteres; sin rutas del sistema de archivos |
| Base | `$HOME/.local/share/sdlc-manager/personal/sdlc_manager.db` |

## Revisión independiente (contexto fresco) y correcciones

Sin hallazgos altos. La revisión confirmó que el refactor de Sonar no cambia el comportamiento: comparó `_check_unique_keys` entre `origin/main` y la rama con 11 casos YAML, incluidos `<<` en la raíz y anidado, y comparó el atributo privado de `Settings`.

| Hallazgo | Severidad | Corrección |
|---|---|---|
| El perfil vinculado se entregaba a otro proyecto si la configuración no declaraba `project_id` | Media | El perfil solo se usa si la configuración declara un `project_id` UUID igual al pedido; si no, advertencia `PROFILE_PROJECT_UNVERIFIED` (D-47). Prueba nueva. |
| El tope duro del hook cortaba por el final y podía perder advertencias, omitidos y reglas `BLOCK` | Media | Reglas y gates van primero; la línea final de advertencias (códigos con conteo) y omitidos (número) se reserva antes de cortar el cuerpo. Prueba nueva. |
| Literales repetidos (S1192) en pruebas y en `cli.py` | Baja | Constantes en las pruebas, `APPEND` en `cli.py` y `VERSION_KEY` en el compositor. |
| `project_id` inválido en la configuración se informaba como desajuste | Baja | Advertencia `INVALID_ARGUMENT`. Prueba nueva. |
| Steerings y skills fuera de `guard` | Baja | Ahora dentro de `guard`; un fallo queda en `warnings`. Prueba nueva. |
| Skills elegidos también por términos de la fase | Baja | Solo con términos de la tarea (D-45). Prueba nueva. |
| El hook no incluye el cuerpo de los skills | Baja | Intencional por el presupuesto; documentado. |
| README absoluto sobre el presupuesto del hook | Baja | «2.400 por defecto, o `--max-chars`». |
| Errores de sintaxis de argparse fuera de D-10 | Baja | Se mantiene la convención del resto del CLI (salida 2); documentado en la spec y en `docs/mcp-tools.md`. |
| Faltaba este archivo de auditoría | Baja | Creado. |

Después de las correcciones se repitió la verificación completa con los números de la tabla de arriba. No se pasó una segunda revisión independiente.

## Pendiente

- Validar en Kiro Crew y Codex (SPEC-015) y ajustar D-19 y D-44.
- Confirmar D-17, D-18 y D-19 y las propuestas D-44 a D-48 (`docs/vision.md`, sección 7).
