# Requirements Document

## Introduction

SPEC-017 permite instalar y ejecutar SDLC Manager **sin clonar el repositorio**, como los servidores MCP de AWS (`uvx awslabs.<servidor>@latest`). Jorge aprobó el 2026-12-14 hacer esta spec antes de SPEC-013, SPEC-014 y SPEC-015, con dos fases: primero `uvx --from git+https://github.com/jorgesalazardev/SDLC-Manager@vX sdlc-manager` y después PyPI (`uvx sdlc-manager@latest`), que aquí solo se documenta.

Problemas verificados en `main` (`a8064f3`, 2026-12-16):

1. **El wheel no arranca.** `uv build` y `uvx --from dist/sdlc_manager-0.1.0-py3-none-any.whl sdlc-manager` desde un directorio vacío con un `HOME` temporal terminan con `FileNotFoundError: .../site-packages/alembic.ini doesn't exist`: `run_migrations` (`infrastructure/database/migrations.py:13`) busca `alembic.ini` junto a los recursos y el wheel no lo trae; `migrations/env.py:13` llama a `fileConfig` con ese archivo.
2. **El wheel ensucia `site-packages`.** `pyproject.toml` copia `knowledge/` y `migrations/` a la raíz de `site-packages` (`[tool.hatch.build.targets.wheel.force-include]`), con nombres genéricos que pueden chocar con otros paquetes.
3. **La base depende del directorio de trabajo.** `config.py:19` usa `sqlite:///./data/sdlc_manager.db`. Cada cliente lanza el proceso desde otro directorio, así que la base termina en el proyecto del usuario o donde el cliente decida.
4. **Migraciones ajenas.** `run_migrations` usa `<proyecto>/migrations` si existe (`migrations.py:11-13`): un proyecto Django, Flyway o Alembic propio haría que SDLC Manager ejecute migraciones que no son suyas.
5. **El instalador genera un lanzador frágil.** `installer.py:62-73` escribe `uv --project <clon> run ...` con `uv` sin ruta (las apps de escritorio no heredan el `PATH`) y, en un wheel, `sdlc-manager` sin ruta. Para Kiro escribe `<proyecto>/.kiro/settings/mcp.json`, que Kiro Crew no carga (validación de SPEC-016, 2026-12-13). La plantilla del plugin de Codex (`integrations/codex/plugin/mcp.json`) tiene fijo `uv --directory <clon>`.
6. **Actualizar exige editar JSON a mano.** `_set_owned_mapping` rechaza cualquier entrada `sdlc-manager` distinta de la que generaría la versión actual, así que cambiar de versión o pasar del clon a uvx falla con "ya existe con otra configuracion".

## Requisitos confirmados

Confirmados por Jorge el 2026-12-14 (orden de specs y estilo de los MCP de AWS) y por la validación en Kiro Crew de SPEC-016.

### Requirement 1: Recursos dentro del paquete

**User Story:** Como usuario, quiero ejecutar SDLC Manager con `uvx` desde cualquier directorio, para no tener que clonar el repositorio.

#### Acceptance Criteria

1. THE Wheel SHALL incluir políticas (`knowledge/`) y migraciones Alembic dentro del paquete, en `sdlc_manager/_resources/`, y SHALL NOT crear carpetas `knowledge/` ni `migrations/` en la raíz de `site-packages`.
2. THE Sdlc_Manager SHALL localizar esos recursos con `importlib.resources` y, en modo desarrollo, en las carpetas del repositorio.
3. THE Migrations SHALL ejecutarse sin `alembic.ini` y SHALL usar siempre las migraciones propias, nunca `<proyecto>/migrations`.
4. WHEN se ejecuta `uvx --from <wheel o git> sdlc-manager` desde un directorio vacío, THE Mcp_Server SHALL completar `initialize`, listar 21 herramientas y aceptar una herramienta de escritura, sin crear archivos en ese directorio.

### Requirement 2: Base SQLite en el directorio de datos del usuario

**User Story:** Como usuario, quiero que mis datos estén siempre en el mismo lugar, sin importar desde qué carpeta lance el cliente el servidor.

#### Acceptance Criteria

1. WHEN no se define `SDLC_MANAGER_DATABASE_URL`, THE Settings SHALL usar `<directorio de datos>/sdlc_manager.db`.
2. THE directorio de datos SHALL ser `SDLC_MANAGER_DATA_DIR` si existe; si no, `$XDG_DATA_HOME/sdlc-manager` o `~/.local/share/sdlc-manager` en Linux, `~/Library/Application Support/sdlc-manager` en macOS y `%LOCALAPPDATA%\sdlc-manager` en Windows.
3. `SDLC_MANAGER_DATABASE_URL` SHALL conservar la prioridad (Docker la usa).
4. THE Sdlc_Manager SHALL crear la carpeta, si no existe, con permisos `0700` y aplicar las migraciones al arrancar. Una carpeta existente no se modifica.
7. WHEN `SDLC_MANAGER_DATA_DIR` está vacío, THE Settings SHALL ignorarlo; WHEN es relativo, SHALL convertirlo en ruta absoluta al arrancar.
5. THE Sdlc_Manager SHALL NOT agregar dependencias para calcular la carpeta.
6. `uv run alembic upgrade head` en modo desarrollo SHALL usar la misma base que el servidor.

### Requirement 3: Instalador con lanzador portable

**User Story:** Como usuario de Kiro Crew, Claude Code, Codex u OpenCode, quiero que `integrations install` deje una configuración que funcione en apps de escritorio.

#### Acceptance Criteria

1. WHEN SDLC Manager corre instalado (no desde un clon), THE Installer SHALL escribir `<uvx absoluto> --from <origen> sdlc-manager` en la configuración MCP y en los hooks, con el origen de instalación de `direct_url.json` (PEP 610): `git+<url>@<etiqueta o commit>`, `sdlc-manager @ <url>` o `sdlc-manager==<versión>`.
2. THE Installer SHALL quitar usuario y token de una URL de origen HTTP(S) y conservar el `subdirectory` de PEP 610. En SSH el usuario (`git@`) no es secreto y se conserva.
3. WHEN `uvx` no está en el `PATH`, THE Installer SHALL usar `<uv absoluto> tool run --from ...`; si tampoco hay `uv`, SHALL escribir `uvx` y advertirlo en el reporte.
4. WHEN corre desde un clon (modo desarrollo), THE Installer SHALL escribir `<uv absoluto> --project <clon> run --frozen sdlc-manager`.
5. FOR Kiro, THE Installer SHALL escribir el servidor MCP en `~/.kiro/settings/mcp.json` (global) y mantener el hook en el proyecto.
6. FOR Kiro, THE Installer SHALL advertir, sin modificarlos, si `<proyecto>/.kiro/settings/mcp.json` o `~/.kiro/crew/mcp.json` contienen `sdlc-manager`.
7. THE plantilla MCP del plugin de Codex SHALL usar el mismo lanzador.

### Requirement 4: Documentación

#### Acceptance Criteria

1. README e `integrations/*/README.md` SHALL presentar `uvx` como camino principal, con la ruta absoluta de `uvx` para apps de escritorio.
2. La configuración con clon, `uv` absoluto y `--directory` SHALL quedar documentada como "modo desarrollo".
3. THE README SHALL documentar la ubicación de la base, las variables y cómo conservar una base anterior.

## Propuestas incluidas en esta rama

Propuestas de NextiLab para revisión de Jorge; están implementadas, pero pueden retirarse sin afectar los requisitos confirmados.

### Requirement 5: Actualización sin editar JSON [PROPUESTA]

1. WHEN existe una entrada `sdlc-manager` cuyo comando es `uv`, `uvx` o `sdlc-manager` (con o sin ruta) y cuyo último argumento es `sdlc-manager`, THE Installer SHALL tratarla como propia: la reemplaza con respaldo conserva las claves que no genera (por ejemplo `autoApprove`, `env`) y respeta `disabled` si el usuario la desactivó.
3. WHEN los hooks de Claude Code ya tienen una entrada con el marcador `sdlc-manager-managed:claude`, THE Installer SHALL actualizar su comando al lanzador actual sin duplicarla ni tocar hooks ajenos.
2. THE Installer SHALL seguir rechazando una entrada `sdlc-manager` que no cumpla ese patrón, tanto al instalar como al desinstalar.

### Requirement 6: Desinstalación de Kiro por ámbito [PROPUESTA]

1. WHEN se desinstala Kiro con `--scope project`, THE Installer SHALL retirar el hook y las instrucciones del proyecto y conservar la entrada MCP global, con una advertencia.
2. WHEN se desinstala Kiro con `--scope user`, THE Installer SHALL retirar la entrada global.

### Requirement 7: Prueba de distribución opcional [PROPUESTA]

1. `tests/integration/test_distribution_uvx.py` SHALL construir el wheel, comprobar los recursos y ejecutarlo con `uvx` desde un directorio vacío y un `HOME` temporal. Se habilita con `SDLC_MANAGER_RUN_DIST_TESTS=1`, como la prueba Docker.

## Decisiones pendientes

| ID | Decisión | Estado | Recomendación |
|---|---|---|---|
| D-27 | Etiqueta de la fase 1 | Pendiente | El repositorio no tiene etiquetas. Tras el merge, Jorge crea `v0.1.0` sobre el commit de `main` y la publica; la documentación ya usa `@v0.1.0`. Hasta entonces sirve `@main` o un commit. |
| D-28 | Base existente del modo desarrollo (`<clon>/data/sdlc_manager.db`) | Pendiente | No migrarla de forma automática; el README explica cómo copiarla o apuntar `SDLC_MANAGER_DATABASE_URL`. Son datos de prueba de Crew. |
| D-29 | Copia propia de Kiro Crew (`~/.kiro/crew/mcp.json`) | Pendiente | Solo advertir. Crew lee la global sin modificarla y su copia tiene un formato que no controlamos. |
| D-30 | Fase 2: PyPI (`uvx sdlc-manager@latest`) | Pendiente | Requiere licencia (D-04), D-31 y publicar con Trusted Publishing (OIDC de GitHub Actions, sin token guardado). El nombre `sdlc-manager` estaba libre en PyPI el 2026-12-16. |
| D-31 | Paquete `integrations` en la raíz de `site-packages` | Pendiente | Moverlo dentro de `sdlc_manager` antes de PyPI; en uvx el entorno es aislado y el choque no aplica. Fuera de alcance: cambia importaciones de hooks y pruebas. |
| D-32 | Ejecutar la prueba de distribución en CI | Pendiente | Sí, como job aparte (unos 10 s con caché). |

## Fuera De Alcance Inicial

- Publicar en PyPI o crear etiquetas (lo hace Jorge desde su laptop).
- Cambios de esquema, herramientas MCP nuevas o cambios de contrato.
- Mover `knowledge/` y `migrations/` dentro de `src/` en el repositorio.
- Escribir la copia de Kiro Crew o la configuración de clientes no listados.
- Docker: ya fija `SDLC_MANAGER_DATABASE_URL` y no cambia.
