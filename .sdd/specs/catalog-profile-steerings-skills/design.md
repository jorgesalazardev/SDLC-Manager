# Diseño del catálogo: perfil, steerings y skills

## Overview

Un `CatalogLoader` lee un catálogo de archivos en dos fases, lo valida con Pydantic y lo entrega como modelos inmutables. El servidor MCP lo expone como recursos y prompts de solo lectura; `get_task_context` (SPEC-014) y el exportador (SPEC-015) lo consumen. SQLite solo agrega la marca de ámbito (`TAMBITOALMACEN`, D-39).

## Estructura

```text
<raíz-del-catálogo>/            # catálogo central por ámbito (D-03)
  catalog.yaml                  # id, kind (personal|organization), organization_id?, version
  profiles/<id>.yaml
  steerings/<id>.md
  skills/<name>/SKILL.md        # + references/, assets/, scripts/ opcionales
```

Configuración: `SDLC_MANAGER_CATALOG_PATHS`, lista JSON de rutas absolutas, `builtin:<nombre>` o `project:<ruta>` (D-40). A diferencia de `SDLC_MANAGER_POLICY_PATHS`, no usa `resolve_path()`: una ruta relativa nunca se busca en el proyecto ni en los recursos instalados.

### Ejemplos ficticios

```yaml
# profiles/java-quarkus-gitlab.yaml
id: java-quarkus-gitlab
name: Backend Java con Quarkus
version: "1.0.0"
status: approved
language: { name: java, version: "21" }
frameworks: [quarkus, hibernate-orm-panache]
build: maven
testing: [junit5, testcontainers]
ci: gitlab-ci
cloud: aws
preferences: [Preferir inyección por constructor.]
avoid: [Evitar inyección por campo.]
```

```markdown
---
id: quarkus-rest-conventions
title: Convenciones REST con Quarkus
version: "1.0.0"
status: approved
inclusion: fileMatch
fileMatchPattern: ["**/*Resource.java"]
applies_to: { profiles: [java-quarkus-gitlab], phases: [development] }
tags: [rest, quarkus]
---
Cuerpo en Markdown.
```

Un skill usa solo el front matter estándar (`name`, `description`); no se agregan campos propios para que se copie tal cual. `applies_to` es un filtro propio de SDLC Manager; si falta, aplica a cualquier perfil y fase.

## Aislamiento

- `catalog.yaml` es obligatorio. Todas las raíces de una instancia deben coincidir en `kind` y `organization_id`; si no, `CATALOG_REALM_MIXED`.
- Carga en dos fases (D-41): `CatalogLoader._read_manifests()` lee solo los manifiestos y valida el ámbito; `read_content()` abre el contenido después. `load_realm()` es solo la fase 1 (la usan las migraciones).
- Cada ámbito usa su propia base (D-39, D-42). Identidad: `personal`, `organization/<id>` o `sin-catalogo` (`storage_identity()` en `domain/catalog.py`). Ruta predeterminada: `<datos>/personal/`, `<datos>/organization/<id>/` o, sin catálogo, `<datos>/sdlc_manager.db` (`Settings.database_url_for()`). Una URL explícita se usa tal cual.
- `infrastructure/database/realm_guard.py` comprueba y adopta la marca en una transacción `BEGIN IMMEDIATE` (SQLite) o con la clave primaria fija (otros motores). `build_container()` la ejecuta antes de migrar o crear el esquema; `migrations/env.py`, antes de cualquier migración (también con `alembic upgrade` directo). Otra identidad: `STORAGE_REALM_MISMATCH` sin modificar la base. Una base sin marca la adopta la primera identidad, con aviso. Nunca se busca ni se mueve una base antigua. Solo se adopta si `TAMBITOALMACEN` no existe: si la tabla existe sin una marca válida (vacía o sin la fila 1), se rechaza sin escribir con `STORAGE_REALM_MISMATCH` y un mensaje que pide revisión (`StorageRealmUnclaimedError`). La reclamación crea la tabla y la fila en la misma transacción; la migración `0005` solo crea la tabla si falta, después de la reclamación.
- Fuente de configuración (D-43): `Settings.settings_customise_sources` envuelve la fuente `.env` y quita `catalog_paths`, `data_dir`, `database_url` y `project_root` (raíz contra la que se resuelve `project:`) salvo que `SDLC_MANAGER_DOTENV_CATALOG=1` esté en el entorno del proceso. `catalog bind` fija `project_root` al proyecto destino antes de resolver las rutas del catálogo. El `downgrade` de `0005` conserva la marca, para no permitir que otro ámbito adopte la base. El modo offline de Alembic (`--sql`) se rechaza, porque no puede comprobar la marca.
- Orden de arranque (servidor y CLI de eventos): catálogo → marca de ámbito → migraciones → servicios. El punto de entrada ya no migra antes de crear el servidor; un rechazo se informa en stderr con el JSON de D-10 y salida 1.
- La instancia de trabajo no lee el catálogo personal (D-08).
- Las pruebas usan solo contenido ficticio.

## Superficies MCP

| URI o nombre | Contenido | Tipo |
|---|---|---|
| `sdlc://catalog` | Índice del ámbito: perfiles, steerings y skills | Recurso |
| `sdlc://profiles/{id}`, `sdlc://steerings/{id}` | Perfil o steering serializado | Plantilla y recursos concretos |
| Prompt `<name>` | Cuerpo del skill y, si llegan, `task` y `files` | Prompt |

En `MCPServer` (SDK 2.3.0): `@server.resource(uri)` acepta plantillas y `ResourceSecurity` (rechaza recorridos de ruta). Como el número de skills depende del catálogo, los prompts se registran al arrancar con `server.add_prompt(...)`.

## Componentes

| Componente | Responsabilidad |
|---|---|
| `domain/catalog.py` | `StackProfile`, `Steering`, `Skill`, `Realm`, `InclusionMode` |
| `infrastructure/catalog/loader.py` | Lectura en dos fases, validación (claves YAML únicas, glob), límites, ámbito |
| `engines/steering_selector.py` | `select(steerings, context)`: regla de aplicación pura con `fileMatch`, `auto`, `manual` y `applies_to`, reutilizada por SPEC-014; no depende de infraestructura |
| `infrastructure/database/realm_guard.py` | Marca de ámbito de la base (D-39) |
| `config.py` | `resolved_catalog_paths()` (D-40) y `database_url_for(realm)` (D-39) |
| `mcp/resources.py`, `mcp/prompts.py` | Recursos, plantillas y prompts |
| `cli.py` | `catalog validate`, `catalog bind` |

## Pruebas

- Validación: front matter inválido, `auto` sin `description`, identificador inválido, archivo grande, skill sin `name`.
- Aislamiento: mezcla de ámbitos, enlace simbólico fuera de la raíz, recurso de otro ámbito.
- Selección: cada modo de inclusión, borrador excluido.
- Protocolo: `resources/list`, `resources/read`, `prompts/list` y `prompts/get` por MCP en memoria.

## Riesgos

| Riesgo | Mitigación |
|---|---|
| Kiro documenta plantillas de recursos; no está claro si lista recursos concretos | Validarlo en SPEC-015. |
| Soporte de prompts de Codex sin confirmar | Los skills viajan como archivos (SPEC-015). |
| Glob de Kiro distinto del de Python | Probar contra los ejemplos oficiales. |

## Notas de implementación (2026-12-16)

- Componentes adicionales: `infrastructure/catalog/binding.py` (vinculación) y `infrastructure/container.py`, que carga el catálogo antes que todo lo demás: un catálogo inválido o con ámbitos mezclados impide arrancar el MCP y el CLI de eventos (D-37).
- Los recursos se sirven desde memoria: leer un recurso no toca el sistema de archivos. Los recursos concretos tienen prioridad; la plantilla solo responde ids inexistentes o no aprobados.
- Recurso o prompt inexistente o no aprobado: error de protocolo `-32602` cuyo mensaje es el JSON de D-10 con `CATALOG_NOT_FOUND` (D-36). URI con `..`, rutas absolutas o NUL: la rechaza `ResourceSecurity` del SDK como recurso desconocido.
- Selección (D-34): `manual` y `auto` se incluyen solo si se piden por id (o por `name` en `auto`); si no, quedan en `on_demand`. Una lista `applies_to` no vacía exige que el contexto traiga el valor.
- Lectura: archivos ilegibles y bucles de enlaces se reportan como `UNREADABLE` y una subcarpeta que no es carpeta (o un archivo suelto en `skills/`) como `NOT_A_DIRECTORY`, siempre con ruta relativa.
- Glob (D-35), comparado con un autómata de tiempo lineal (sin expresiones regulares): `*` y `?` no cruzan `/`; `**/` cubre cero o más directorios; `{a,b}` alterna; `[...]` es literal. Un patrón sin `/` solo coincide en la raíz.
- Skills: se aceptan los campos opcionales del estándar (`license`, `compatibility`, `metadata`, `allowed-tools`); el estado se lee de `metadata.status`. Solo `approved` se publica; sin estado el skill se carga pero no se publica (D-33). `has_scripts` solo se marca: no se lee ni ejecuta `scripts/`.
- YAML: un `SafeLoader` compone el documento y rechaza claves repetidas en cualquier mapa, también anidado, antes de construirlo (`DUPLICATE_KEY` con archivo y campo, p. ej. `metadata.status`). Los alias se revisan una sola vez.
- Glob: el presupuesto de 64 alternativas se comprueba al producir cada alternativa; al superarlo se lanza `GlobPatternError` y el cargador lo reporta como `INVALID_PATTERN`.
- Inmutabilidad: listas del YAML guardadas como tuplas, `Skill.metadata` como `MappingProxyType` (se serializa como objeto) y los índices de `Catalog` como copias de solo lectura.
- Vinculación (D-38): `"catalog": {"profile_id", "kind", "organization_id"?}` en `.sdlc-manager/config.json`, conservando `project_id`. Re-vincular a otro ámbito se rechaza con `CATALOG_REALM_MIXED` y un proyecto de otro ámbito no recibe perfil. No se escribe si `.sdlc-manager` o `config.json` son enlaces simbólicos, y se conservan los permisos del archivo.

## Correctness Properties

1. Un catálogo con ámbitos mezclados nunca arranca.
2. Un steering o skill `draft` o `rejected` nunca se sirve.
3. Ningún script de skill se ejecuta dentro del servidor.
4. Ningún recurso revela rutas del sistema de archivos.
5. Una mezcla de ámbitos se rechaza sin abrir contenido de ninguna raíz.
6. Una base marcada con un ámbito nunca la abre otro ámbito, ni la ejecución sin catálogo; el rechazo ocurre antes de migrar o escribir.
7. El proyecto nunca sustituye un catálogo central: solo `project:` carga desde el proyecto.
8. Solo un skill `approved` se publica.
