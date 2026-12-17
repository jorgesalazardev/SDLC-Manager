# Exportación nativa (SPEC-015)

`sdlc-manager export` traduce el catálogo del ámbito activo (SPEC-013) a los archivos que
cada cliente carga solo: steerings, `AGENTS.md` o `CLAUDE.md`, skills y hooks. No
reemplaza a `sdlc-manager init` ni a `integrations` (que registran el MCP).

```bash
# Plan sin escribir nada; luego aplicar, consultar y retirar.
sdlc-manager export plan  kiro --target global    --catalog-path builtin:catalog-demo
sdlc-manager export apply kiro --target global    --catalog-path builtin:catalog-demo --confirm-realm personal
sdlc-manager export apply kiro --target workspace --project-root . --catalog-path builtin:catalog-demo
sdlc-manager export apply codex       --project-root . --catalog-path builtin:catalog-demo
sdlc-manager export apply claude-code --project-root . --catalog-path builtin:catalog-demo
sdlc-manager export status codex --project-root .
sdlc-manager export remove codex --project-root .
```

Opciones: `--target global|workspace` (global solo para Kiro; por defecto `workspace`),
`--dry-run` en `apply` y `remove`, `--cli-fallback` (Kiro: `fileMatch` y `auto` como
`always`, para Kiro CLI V1/V2), `--no-hooks`, `--include-global-content` (Kiro workspace) y `--hook-phase <fase>` (por defecto
`development`). El primer destino global exige `--confirm-realm <ambito>`; el recibo privado
queda en el directorio de datos del usuario y el estado local no se reasigna automáticamente. Sin `--catalog-path` se usa `SDLC_MANAGER_CATALOG_PATHS` del entorno del
proceso (D-40, D-43); sin catálogo no hay exportación (`CATALOG_NOT_FOUND`, D-42).

## Qué se exporta

Solo contenido `approved` (D-33): perfil vinculado, steerings y skills. Borradores,
rechazados y skills sin `metadata.status` nunca salen del catálogo.

| Pieza | Kiro global (`~/.kiro` o `$KIRO_HOME`) | Kiro workspace (`<repo>/.kiro`) | Codex (proyecto) | Claude Code (proyecto) |
|---|---|---|---|---|
| Perfil vinculado | — | `steering/sdlc-stack-profile.md` (`always`) | Bloque en `AGENTS.md` | Bloque en `CLAUDE.md` |
| Steering sin filtro de perfil | `steering/<id>.md` (4 modos) | — | `always`: bloque; `fileMatch`: sección condicional (`PARTIAL`); `manual`/`auto`: skill `steering-<id>` (`PARTIAL`) | `always`: bloque; `fileMatch`: `.claude/rules/<id>.md` con `paths:`; `manual`/`auto`: skill `steering-<id>` |
| Steering del perfil vinculado | — | `steering/<id>.md` (4 modos) | Igual que la fila anterior | Igual que la fila anterior |
| Skill | `skills/<name>/SKILL.md` | — | `.agents/skills/<name>/SKILL.md` | `.claude/skills/<name>/SKILL.md` |
| Hook de contexto | `hooks/sdlc-manager-context.json` (`SessionStart`, `v1`) | — | Entrada `SessionStart` en `.codex/hooks.json` | No (lo instala `integrations install claude-code`) |

- Reglas de ámbito, skills y hook globales; perfil de proyecto en workspace. Usa
  `--include-global-content` solo cuando prefieras una instalación autocontenida en el repo.
- Codex limita `AGENTS.md` a 32 KiB combinados: si el archivo resultante los supera,
  `apply` lo rechaza (`TOO_LARGE`).
- Solo se exporta `SKILL.md`: `scripts/` del skill no se copia (degradación informada).
- `applies_to.phases` no tiene equivalente en los clientes: se informa como degradación.
- El hook ejecuta `sdlc-manager context --project-root . --phase <fase> --format hook`
  desde el `PATH` del cliente; ese entorno necesita `SDLC_MANAGER_CATALOG_PATHS`. Solo
  entrega contexto: ningún archivo exportado bloquea acciones (Requirement 4.2, D-22).

Cada archivo exportado lleva un comentario `sdlc-manager-managed` con el ámbito y el id
del catálogo de origen, sin rutas absolutas (Requirement 2.6). En `AGENTS.md` y
`CLAUDE.md` el contenido va entre `<!-- sdlc-manager-export:start -->` y
`<!-- sdlc-manager-export:end -->`, distintos del bloque de `integrations`.

## Seguridad y reversibilidad

- **Plan primero:** `plan` y `status` no escriben. Cada archivo lleva acción
  (`create`, `update`, `unchanged`, `remove`, `conflict`), tipo (`context` o
  `activation`), soporte (`NATIVE`, `PARTIAL`, `NOT_VERIFIED`) y degradaciones. El campo
  `validation` siempre dice `PENDIENTE` hasta una sesión real (Requirement 4.3).
- **Todo o nada frente a conflictos:** archivo ajeno con el mismo nombre (`UNMANAGED`),
  parte administrada editada a mano (`MODIFIED`), marcadores rotos (`INVALID_MANAGED`) o
  `TOO_LARGE` hacen que `apply` y `remove` respondan `EXPORT_CONFLICT` sin tocar nada. Un
  archivo idéntico al exportado se adopta. No hay `--force`: el usuario decide qué hacer
  con su edición.
- **Manifiesto por destino:** `.sdlc-manager/exports/<cliente>.json` (en el repo o dentro
  de `~/.kiro`) guarda la huella SHA-256 de cada parte administrada; `status` informa
  `in_sync`, `pending`, `outdated`, `missing`, `stale` o el conflicto. Un elemento que
  deja de estar aprobado se retira en el siguiente `apply`.
- **Ámbito:** el manifiesto vincula el destino a un ámbito. Otro ámbito, o un proyecto
  vinculado a otro ámbito en `.sdlc-manager/config.json`, responde `REALM_MISMATCH` (D-08).
- **Rutas:** todo destino es relativo a la raíz elegida, normalizado y sin `..`; ningún
  componente existente puede ser un enlace simbólico (`UNSAFE_PATH`). La carpeta de
  estado nunca es destino de exportación.
- **Escritura:** temporal en la misma carpeta, `fsync` y `os.replace`, conservando el
  modo. Antes de modificar o retirar un archivo existente se copia a
  `.sdlc-manager/exports/backups/<cliente>-<marca UTC>/`.
- **Retiro:** si nadie tocó un archivo desde la última exportación, `remove` restaura byte
  a byte la copia original guardada la primera vez (saltos de línea, formato JSON y
  `"hooks": {}` incluidos). Si el usuario lo editó fuera de la parte administrada, quita
  solo el bloque o las entradas propias de `AGENTS.md`, `CLAUDE.md` y
  `.codex/hooks.json` y deja sus cambios. Solo borra archivos que creó la exportación;
  un archivo que ya existía (también uno idéntico adoptado) nunca se borra. Elimina las
  carpetas vacías que dejó. Las copias de `backups/` se conservan.
- **Manifiesto no confiable:** un recibo local fuera del repo verifica cada manifiesto.
  Si falta o no coincide, el destino no se modifica. Las copias originales se verifican
  antes de restaurar. No borres el recibo ni lo copies entre maquinas; una recuperacion
  interrumpida requiere inspeccionar el destino y las copias.
- **Límites conocidos:** se serializan las escrituras por destino; si queda un bloqueo tras terminar el proceso, revisa el estado y las copias antes de retirarlo. Un fallo de E/S revierte los cambios reemplazables en la misma ejecución; el limite de Codex es combinado y configurable; este plan solo valida el `AGENTS.md` de raiz, no el consumo total de archivos anidados; el destino global de Kiro exige confirmar explícitamente el ámbito inicial y no consulta la vinculación del proyecto. Si se
  borra a mano el bloque de `AGENTS.md` o `CLAUDE.md`, `status` lo informa como
  `outdated` (acción `update`) y `apply` lo vuelve a agregar.
- **Git:** conviene agregar `.sdlc-manager/exports/` a `.gitignore` (manifiestos y
  copias de seguridad son locales de cada máquina).
- **Errores:** el CLI responde con el JSON de D-10 (`error_code`, `message`, `retryable`) y
  sale con 40 (rechazo), 50 (fallo) o 51 (reintentable), sin rutas absolutas ni trazas.

## Validación en un cliente real

`builtin:catalog-e2e` es un catálogo ficticio con marcas únicas (`SDLCM-E2E-*`) para
la matriz a–j de la spec. Úsalo en un proyecto temporal, registra el resultado con
[la plantilla](native-export-validation-template.md) en
`.sdd/audit/<fecha>-<cliente>-e2e.md` y termina con `export remove` en los dos destinos:
Usa un `HOME` temporal para aislar la prueba; la vinculacion global persiste en el recibo local aun despues del retiro.

```bash
cd "$(mktemp -d)" && git init -q
export SDLC_MANAGER_CATALOG_PATHS='["builtin:catalog-e2e"]'
sdlc-manager catalog bind --project-root . --profile e2e-perfil
sdlc-manager export apply kiro --target global --confirm-realm personal
sdlc-manager export apply kiro --target workspace --project-root .
```
