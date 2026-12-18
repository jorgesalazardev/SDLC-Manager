# Evidencia de validación local de SPEC-015 (exportación nativa a Kiro, Codex y Claude Code)

## Alcance

Tareas 1 a 4 de SPEC-015 en la rama `feat/spec-015-native-export`, sobre `main` `7fc55ff` (PR 36 fusionado). Entorno: Linux, uv, Python 3.12.16 y 3.14.10. El catálogo `builtin:catalog-e2e` y todo el contenido de prueba son ficticios. Ninguna fila de esta evidencia es una validación en un cliente real: el campo `validation` del informe sigue en `PENDIENTE` (Requirement 4.3) hasta completar `docs/native-export-validation-template.md`.

## Validación local (2026-12-16)

| Comando | Python 3.12.16 | Python 3.14.10 |
|---|---|---|
| `pytest -q` | 515 passed, 2 skipped (Docker y distribución, opcionales) | 515 passed, 2 skipped |
| `SDLC_MANAGER_RUN_DIST_TESTS=1 pytest tests/integration/test_distribution_uvx.py` | — | 1 passed |
| `ruff check .` / `ruff format --check .` | Sin hallazgos / 258 archivos | Sin hallazgos / 258 archivos |
| `mypy src` | Sin errores en 71 archivos | Sin errores en 71 archivos |
| `git diff --check` / `uv lock --check` | Limpio / sin cambios de dependencias | — |
| Cobertura de líneas nuevas o cambiadas en `src/` (diff contra la base, pruebas en proceso) | — | 828/828 (100 %), sin ramas parciales en `infrastructure/export` |
| Complejidad cognitiva (`complexipy`) | — | Máximo 10 (`plan_kiro`); umbral de Sonar 15 |

## Prueba de humo con el paquete construido

`uv build` y `uvx --from <wheel> sdlc-manager` con `HOME` temporal y `SDLC_MANAGER_CATALOG_PATHS=["builtin:catalog-e2e"]`. El proyecto tenía un `AGENTS.md` propio con CRLF y sin salto final.

| Paso | Resultado |
|---|---|
| `catalog bind --profile e2e-perfil` | Salida 0 |
| `export apply kiro --target global` | 6 `create` (4 steerings, 1 skill, 1 hook) |
| `export apply kiro` (workspace) | 2 `create` (perfil y steering del perfil) |
| `export apply codex` | 1 `update` (bloque en `AGENTS.md`), 4 `create` |
| `export status codex` | 5 `unchanged` (`in_sync`) |
| Contenido en borrador (`BORRADOR`) | No aparece en ningún archivo exportado (D-33) |
| `export remove codex` | 5 `remove`; `AGENTS.md` idéntico byte a byte al original |
| `export remove kiro` (workspace y global) | 2 y 6 `remove`; solo quedan `.sdlc-manager/config.json` y las copias de `backups/` |
| `export plan codex` sin catálogo | `{"error_code": "CATALOG_NOT_FOUND", ...}`, salida 40 |

## Revisión independiente y correcciones

Revisión en contexto nuevo sobre el commit local. Sin hallazgos altos. Confirmó D-33, aislamiento de ámbito (D-08, D-39..D-43), rechazo de enlaces simbólicos, ausencia de inyección en front matter y hooks, errores D-10 sin rutas absolutas y la honestidad de `NOT_VERIFIED`/`PENDIENTE`.

| Hallazgo | Corrección |
|---|---|
| Media M1: un manifiesto manipulado podía retirar archivos del usuario con su huella | Cada plan declara su `scope` (rutas exactas o prefijos por cliente y destino); un manifiesto con rutas fuera de él, otro cliente u otro destino responde `EXPORT_CONFLICT` sin tocar nada. Un archivo completo sin `sdlc-manager-managed` es `UNMANAGED` y no se retira. Pruebas: `test_tampered_manifest_is_rejected`, `test_manifest_cannot_delete_unmarked_user_files`. |
| Media M2: el retiro no devolvía el contenido del usuario byte a byte (saltos de línea, JSON reformateado, `"hooks": {}` perdido) | La primera escritura sobre un archivo ajeno guarda `original_backup`; `FileRecord.written` guarda la huella de lo escrito. Si el archivo no cambió desde entonces, `remove` restaura el original exacto; si el usuario lo editó, quita solo lo propio. `_original` solo lee copias bajo `.sdlc-manager/exports/backups/`. Pruebas: `test_remove_restores_preexisting_files_byte_for_byte` (3 casos), `test_remove_keeps_user_edits_outside_the_block`, `test_block_falls_back_to_strip_without_a_trusted_backup`. |
| Media M3: un archivo idéntico adoptado se borraba al retirar | Nunca se borra un archivo con `created` falso. Prueba: `test_adopted_file_is_never_deleted` (con y sin copia original). |
| Baja B1: el límite de 32 KiB no se comprobaba si el bloque no cambiaba | Se mide el contenido final aunque la acción sea `unchanged`. Prueba: `test_codex_size_limit_also_when_unchanged`. Los `AGENTS.md` anidados no se suman (documentado). |
| Baja B2: bloque borrado a mano | Comprobado: `status` lo informa `outdated` y `apply` lo vuelve a agregar. Prueba: `test_block_deleted_by_hand_is_reported_and_restored`; documentado. |
| Baja B3: el destino global no consulta la vinculación del proyecto | Documentado (lo protege su manifiesto; un ámbito por máquina, D-49). |
| Baja B4 y B5: sin bloqueo entre procesos; escritura parcial ante un error de E/S | Riesgo aceptado y documentado: `status` lo detecta y un nuevo `apply` completa. Las copias de seguridad se conservan tras `remove`. |
| Baja B6: literal de front matter repetido en pruebas | Constante `ALWAYS_HEADER`. |
| Baja B7: más de una llamada dentro de `pytest.raises` (S5778) | Petición y servicio se preparan antes del bloque. |
| Nota: `.sdlc-manager/` no está en `.gitignore` | Documentado: se recomienda ignorar `.sdlc-manager/exports/`. |

## Pendiente

Tareas 6 (validación real con Kiro IDE/CLI, Codex y Claude Code según la plantilla), 7 y 8 de `tasks.md`. Decisiones D-49 a D-54 en `docs/vision.md` quedan como propuestas hasta que Jorge las acepte.


## Ajustes posteriores de seguridad e integridad (2026-12-17)

Se corrigieron defectos detectados en una revisión posterior. No se modificó el instalador
de integraciones ni se cambiaron sus marcadores.

- apply conserva cambios ajenos detectados al reaplicar; remove restaura el backup
  byte a byte solo si la huella completa coincide y la copia conserva su huella original.
- El manifiesto se valida contra un recibo local fuera del repo; si falta o cambia, las
  operaciones se detienen sin tocar los archivos. El ámbito global de Kiro requiere
  confirmación inicial y la vinculación no desaparece con remove.
- Se serializan escrituras por destino, se validan todas las acciones antes de aplicar,
  se revierte un lote ante fallo de escritura y se usan operaciones de archivo sin seguir
  enlaces simbólicos en POSIX. Los archivos locales de exportación quedan ignorados por Git.
- El hook comprueba ámbito e ids de catálogo antes de crear o migrar almacenamiento.
  Los errores de export, incluidos argumentos y configuración, responden con JSON D-10
  sin rutas absolutas ni trazas.
- Codex y Claude conservan el modo manual en la metadata soportada por cada cliente;
  los formatos que requieren sesión real siguen marcados NOT_VERIFIED.

Validación de este ajuste: 82 pruebas específicas de exportación aprobaron. ruff check,
ruff format --check, mypy src y git diff --check también aprobaron. Una ejecución completa de pytest quedó bloqueada
por timeout de 60 segundos en test_malformed_dotenv_catalog_does_not_break_subprocess_startups
(al iniciar el servidor MCP con stdin cerrado); una segunda pasada excluyendo esa prueba
se interrumpió sin resultado, por lo que no se registra como validación completa.
No se realizaron sesiones reales de Kiro, Codex o Claude Code.
## Revalidación local (2026-12-17)

Entorno: Linux, Python 3.14.7 y MCP 2.3.0. Se preservaron los cambios existentes del
checkout y no se hicieron commits ni push.

| Comando | Resultado |
|---|---|
| `uv run pytest -q tests/integration/test_catalog_dotenv.py` | 11 passed |
| `uv run pytest -q tests/integration/test_mcp_official_stdio.py` | 1 passed; repetido 3 veces sin fallo |
| `SDLC_MANAGER_RUN_DOCKER_TESTS=1 SDLC_MANAGER_RUN_DIST_TESTS=1 uv run pytest -q` | 520 passed, sin skips |
| `uv run ruff check .` | Sin hallazgos |
| `uv run ruff format --check .` | 260 archivos ya formateados |
| `uv run mypy src` | Sin errores en 72 archivos |
| `uv lock --check` | Dependencias resueltas, sin cambios |
| `git diff --check` | Sin errores |

El bloqueo anterior al cerrar `stdin` durante solicitudes MCP no se reprodujo en esta
revalidación. La prueba actual espera las cuatro respuestas JSON-RPC antes de cerrar
`stdin`, evitando cancelar solicitudes en vuelo con el transporte stdio oficial.
Las advertencias observadas son deprecaciones de `asyncio` en `pytest-asyncio` y de
configuración de `prepend_sys_path` en Alembic; no causaron fallos.
