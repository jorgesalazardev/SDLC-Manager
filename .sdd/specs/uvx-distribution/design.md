# Diseño: distribución con uvx

## Overview

Cuatro cambios pequeños, sin dependencias nuevas ni cambios de esquema: recursos dentro del paquete, base en el directorio de datos del usuario, lanzador portable en el instalador y documentación con `uvx` como camino principal.

```mermaid
flowchart LR
    C[Cliente MCP / hook] -->|uvx --from git+...@v0.1.0 sdlc-manager| U[uvx: entorno aislado en caché]
    U --> M[__main__: migraciones + servidor stdio]
    M --> R[resources.resource_root: sdlc_manager/_resources]
    M --> D[(~/.local/share/sdlc-manager/sdlc_manager.db)]
    I[integrations install] --> L[launcher.runtime_command]
    L -->|direct_url.json PEP 610| CFG[~/.kiro/settings/mcp.json, .mcp.json, hooks]
```

## 1. Recursos dentro del paquete

- `pyproject.toml:37-39`: `force-include` copia `knowledge/` y `migrations/` a `sdlc_manager/_resources/` dentro del wheel. El repositorio no cambia de estructura, así que `traceability.yaml`, los docs y Docker siguen igual.
- `resources.py:13` (`resource_root`): primero `importlib.resources.files("sdlc_manager") / "_resources"` (wheel); si no existe, busca hacia arriba la carpeta con `knowledge/` y `migrations/` (clon, modo editable y Docker, que copia ambas a `/app`). No se soporta importar desde un zip; uv y pip siempre descomprimen.
- `resources.py:29` (`integrations_root`) y `resources.py:34` (`checkout_root`): el instalador sabe si corre desde un clon (hay `pyproject.toml` y `src/sdlc_manager` junto al paquete `integrations`) o instalado.
- `migrations.py:10` (`run_migrations`): `Config()` sin archivo, `script_location` siempre desde `resource_root` y `%` escapado para `configparser`. Ya no mira `<proyecto>/migrations`.
- `migrations/env.py`: si `sqlalchemy.url` está vacío (invocación `uv run alembic`), toma la URL de `Settings`; `alembic.ini` ya no fija `./data`.

## 2. Base en el directorio de datos del usuario

- `resources.py:42` (`user_data_dir`): XDG en Linux, `Application Support` en macOS, `LOCALAPPDATA` en Windows. Unas 15 líneas; no se agrega `platformdirs` por una sola función.
- `config.py:33-40`: `database_url` vacío por defecto; un validador `after` lo completa con `data_dir` (`SDLC_MANAGER_DATA_DIR`) o `user_data_dir()`. `SDLC_MANAGER_DATABASE_URL` sigue teniendo prioridad, así que Docker no cambia.
- `db.py:15` (`ensure_sqlite_directory`): crea la carpeta con `0700` si no existe; no cambia los permisos de una existente. Lo usan el motor y las migraciones, que corren antes que el motor.

## 3. Lanzador del instalador

`infrastructure/integrations/launcher.py` separa la decisión del instalador (SRP) y se prueba sin subprocesos:

| Situación | Comando escrito |
|---|---|
| Clon (`checkout_root` existe) | `<uv absoluto> --project <clon> run --frozen sdlc-manager` |
| Instalado, `uvx` en `PATH` | `<uvx absoluto> --from <origen> sdlc-manager` |
| Instalado, solo `uv` | `<uv absoluto> tool run --from <origen> sdlc-manager` |
| Sin `uv` ni `uvx` | `uvx --from <origen> sdlc-manager` y advertencia en el reporte |

- `--project` se mantiene en modo desarrollo: no cambia el directorio de trabajo, que los hooks necesitan para resolver el proyecto. Antes fallaba porque la base era relativa al directorio; con la base en el directorio de datos ya no importa.
- `install_source` (`launcher.py:44`) lee `direct_url.json` (PEP 610) del paquete instalado: git → `git+<url>@<requested_revision o commit_id>`; archivo o carpeta → `sdlc-manager @ <url>`; PyPI o sin metadatos → `sdlc-manager==<versión>`. Así la configuración reproduce exactamente lo que el usuario ejecutó. `strip_credentials` (`launcher.py:66`) quita usuario y token.
- `is_managed_launcher` (`launcher.py:80`) reconoce entradas de cualquier versión: el ejecutable es `uv`, `uvx` o `sdlc-manager` y el último argumento es `sdlc-manager`. `_set_owned_mapping` (`installer.py:682`) las reemplaza conservando claves ajenas y el `disabled` del usuario; `_remove_json_entry` (`installer.py:872`) las retira. Los hooks de Claude Code con el marcador propio se actualizan con `_refresh_hook_command`. Una entrada ajena con el mismo nombre se sigue rechazando.

### Kiro

- `_kiro_mcp_config` (`installer.py:706`): siempre `~/.kiro/settings/mcp.json`. Según la documentación de Crew, Crew lee ese archivo sin modificarlo y no carga servidores de proyecto (`docs/vision.md`, sección 5.1).
- El hook sigue en `<ámbito>/.kiro/hooks/`; el respaldo y la reversión cubren el archivo global porque está en `_provider_paths`.
- `_kiro_warnings` (`installer.py:709`): avisa si hay `sdlc-manager` en el `mcp.json` del proyecto o en `~/.kiro/crew/mcp.json`; no los toca (D-29).
- `_uninstall_kiro` (`installer.py:422`): con `--scope project` conserva la entrada global y lo advierte; con `--scope user` la retira.

### Codex

`integrations/codex/plugin/mcp.json` usa los marcadores `"__SDLC_MANAGER_EXECUTABLE__"` y `["__SDLC_MANAGER_ARGS__"]`, que siguen siendo JSON válido; `_install_codex` los reemplaza con el comando real (`installer.py:405`).

## 4. Fase 2: PyPI (solo diseño)

1. Resolver D-04 (licencia) y D-31 (mover `integrations` dentro de `sdlc_manager`).
2. Job de publicación con Trusted Publishing (OIDC) al crear una etiqueta `v*`; sin tokens en secretos.
3. El lanzador no cambia: `direct_url.json` no existe en una instalación desde PyPI y se escribe `sdlc-manager==<versión>`. La documentación agregaría `uvx sdlc-manager@latest`.

## Seguridad y costo

- La base y su carpeta quedan solo para el usuario (`0700`).
- Los archivos de configuración nunca reciben credenciales de la URL de origen.
- Una etiqueta fija la versión; `@main` es posible, pero cambia sin aviso.
- Sin costo de infraestructura: GitHub sirve el código y `uvx` cachea el entorno.

## Testing Strategy

- En proceso (cuentan para la cobertura de Sonar): `tests/unit/test_distribution.py` (recursos, directorio por plataforma, `Settings`, migraciones, lanzador, PEP 610) y `tests/integration/test_distribution_installer.py` (instalador en modo distribuido, actualización, entrada ajena, advertencias de Kiro, sin `uv`).
- `tests/conftest.py` aísla `HOME` y `XDG_DATA_HOME` en todas las pruebas: el instalador de Kiro escribe la configuración global.
- Opcional: `tests/integration/test_distribution_uvx.py` (`SDLC_MANAGER_RUN_DIST_TESTS=1`) construye el wheel y hace un handshake MCP real con `uvx`.

## Riesgos

| Riesgo | Mitigación |
|---|---|
| `uvx` con una rama (`@main`) consulta el remoto y cambia de versión sin aviso | Documentar etiquetas (D-27). |
| La app de escritorio no tiene `git` en su `PATH` y no puede descargar desde git | `git` suele estar en `/usr/bin`; documentado en Kiro Crew. PyPI (fase 2) lo elimina. |
| Usuarios del modo desarrollo dejan de ver su base anterior | README, D-28. |
| El reemplazo de una entrada previa cambia la configuración del usuario | Solo si el patrón es de SDLC Manager; con respaldo; conserva claves ajenas. |
| Arranque de `uvx` en cada hook | Medido: unos 1,1 s con caché (igual que un wheel local). |
| `resolve_path` prefiere `<proyecto>/knowledge/rules` si existe (ya pasaba en `main`); con uvx el servidor corre desde el proyecto del usuario | Documentado; si molesta, limitarlo a modo desarrollo en SPEC-013 (catálogo). |
| En Windows los comandos de hooks usan `shlex.join` (sintaxis POSIX); una ruta de `uvx` con espacios no funcionaría en `cmd.exe` | Windows no está validado; fuera de alcance. |
| Token en la query de la URL de origen | No aplica a GitHub público; solo se limpian usuario y token de HTTP(S). |
