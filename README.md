# SDLC Manager

Servidor MCP local para gobernanza del ciclo de vida de desarrollo de software, memoria técnica y evaluación determinista de políticas.

## Descripción

SDLC Manager permite consultar experiencias técnicas, detectar riesgos, registrar evidencias y evaluar gates con decisiones `PASS`, `WARN` o `BLOCK`. El MVP funciona sin servicios externos, credenciales externas ni conectividad de red durante su ejecución.

Las políticas se declaran en YAML y se validan con Pydantic. El motor de políticas no usa `eval`, `exec`, LLM ni acceso a sistemas de producción.

## Características

- Servidor MCP con transporte `stdio` basado en MCP Python SDK `2.3.0`.
- Persistencia local SQLite mediante SQLAlchemy 2.x y migraciones Alembic.
- Reglas deterministas con operadores cerrados.
- Memoria de experiencias con búsqueda textual local.
- Workflow SDLC predeterminado, versionado y personalizable por proyecto.
- Memoria clasificada y prácticas de ingeniería separadas de las políticas obligatorias.
- Evidencias `PENDING`, `VERIFIED` o `REJECTED` con verificación humana explícita.
- Aislamiento de datos por proyecto.
- Procesamiento idempotente de eventos SDLC normalizados.
- CLI universal para procesar eventos desde stdin sin iniciar MCP.
- Engineering Companion con recuperación contextual de experiencias y lector
  opcional de estado SDDNXP en modo lectura.
- Instalador no destructivo de integraciones por proyecto para Kiro, Codex,
  OpenCode y Claude Code.
- Paquetes de conocimiento genéricos y de demostración.
- Catálogo por ámbito (personal u organización) con perfiles de stack, steerings y
  skills en archivos versionables, expuestos como recursos y prompts MCP de solo
  lectura (SPEC-013).
- Contexto de tarea en una sola llamada (`get_task_context` y `sdlc-manager context`):
  perfil, steerings, reglas, prácticas, experiencias, skills y gates, con presupuesto
  de caracteres y salida para hooks (SPEC-014).
- Imagen Docker multi-stage con volumen persistente en `/app/data`.

## Arquitectura

```mermaid
flowchart LR
    C[Cliente MCP] -->|stdio| M[Interfaz MCP]
    H[Hooks o scripts] -->|stdin JSON| L[CLI universal]
    L --> E[SDLC Event Processor]
    M --> A[Application Services]
    E --> A
    A --> W[Workflow Engine]
    A --> P[Policy Engine]
    A --> R[Practice y Experience Engine]
    A --> V[Evidence Engine]
    W --> D[(SQLite + Alembic)]
    P --> D
    R --> D
    V --> D
```

La lógica de negocio se ejecuta desde servicios Python independientes del transporte MCP. Los detalles están en [docs/architecture.md](docs/architecture.md).

## Requisitos

- [`uv`](https://docs.astral.sh/uv/) (incluye `uvx`). `uv` descarga Python 3.12 si hace falta.
- `git`, para instalar desde GitHub.
- Docker, únicamente para la ejecución contenedorizada.

## Inicio rápido (recomendado: `uvx`, sin clonar)

SDLC Manager usa transporte MCP `stdio`. Por eso, **no se inicia como un
servicio permanente ni requiere un puerto**: el cliente MCP inicia el proceso
cuando necesita utilizarlo y lo finaliza al cerrar la sesión.

Igual que los servidores MCP de AWS, se ejecuta con `uvx` directamente desde
el repositorio, fijando una versión (SPEC-017):

```bash
uvx --from git+https://github.com/jorgesalazardev/SDLC-Manager@v0.1.0 sdlc-manager
```

`uvx` crea un entorno aislado y lo guarda en su caché: la primera ejecución
descarga y construye el paquete; las siguientes arrancan desde la caché. Las
políticas, la plantilla SDLC y las migraciones viajan dentro del paquete, y la
base SQLite se crea y migra sola en el directorio de datos del usuario (ver
[Datos locales](#datos-locales)).

El flujo mínimo es:

1. Instalar `uv` y obtener la ruta absoluta de `uvx` con `which uvx` (por
   ejemplo `/home/USUARIO/.local/bin/uvx`).
2. Configurar SDLC Manager en el cliente MCP (ver [Configuración MCP](#configuración-mcp))
   o dejar que lo haga `sdlc-manager integrations install`.
3. Reiniciar o recargar el cliente.
4. Confirmar que el cliente descubra `health_check` y las demás herramientas.
5. Invocar las herramientas desde el cliente. Las políticas no se ejecutan por
   el solo hecho de instalar el servidor.

La configuración MCP tampoco activa eventos automáticamente. Para activación
automática se requiere un Hook, plugin o script que invoque el CLI; esas
capacidades se documentan por cliente en [integrations/](integrations/).

Para actualizar, cambie la etiqueta (`@v0.1.0`) por la nueva versión y vuelva a
ejecutar `integrations install`; la entrada anterior de SDLC Manager se
reemplaza con respaldo. La publicación en PyPI (`uvx sdlc-manager@latest`) es
una fase posterior (decisión D-30).

## Datos locales

| Plataforma | Base SQLite predeterminada |
|---|---|
| Linux | `$XDG_DATA_HOME/sdlc-manager/sdlc_manager.db` o `~/.local/share/sdlc-manager/sdlc_manager.db` |
| macOS | `~/Library/Application Support/sdlc-manager/sdlc_manager.db` |
| Windows | `%LOCALAPPDATA%\sdlc-manager\sdlc_manager.db` |

- `SDLC_MANAGER_DATA_DIR` cambia la carpeta; `SDLC_MANAGER_DATABASE_URL` define la
  URL completa y tiene prioridad.
- Si la carpeta no existe, se crea con permisos solo para el usuario (`0700`); las
  migraciones se aplican al arrancar (`SDLC_MANAGER_AUTO_MIGRATE=true`).
  Use una ruta absoluta en `SDLC_MANAGER_DATA_DIR`; una relativa se resuelve
  contra el directorio desde el que arranca el proceso.
- Con catálogo, cada ámbito usa su propia subcarpeta: `<datos>/personal/` u
  `<datos>/organization/<id>/`. Sin catálogo se conserva la ruta de la tabla. Cada
  base guarda su identidad de ámbito (`personal`, `organization/<id>` o
  `sin-catalogo`) y se rechaza con `STORAGE_REALM_MISMATCH` si la abre otro
  ámbito, también con `SDLC_MANAGER_DATABASE_URL`; nunca se reasigna. Una base
  anterior sin marca la adopta, con aviso, el primer ámbito que la abre, solo si el
  operador la apunta con `SDLC_MANAGER_DATABASE_URL` o si está en la ruta de ese ámbito:
  abrir no es buscar. Si ya usó SPEC-013 con un catálogo `personal` antes de esta
  separación, su base sigue en `<datos>/sdlc_manager.db`; para conservarla, apunte
  `SDLC_MANAGER_DATABASE_URL` a ella (D-39, D-42).
- La ubicación ya no depende del directorio desde el que el cliente lanza el
  proceso. Si usaba el modo desarrollo anterior, su base está en
  `<clon>/data/sdlc_manager.db`: cópiela a la carpeta nueva o apunte
  `SDLC_MANAGER_DATABASE_URL` a ella. No hay migración automática (D-28).

## Catálogo: perfiles, steerings y skills

`SDLC_MANAGER_CATALOG_PATHS` recibe una lista JSON de raíces de un mismo ámbito; sin
valor no hay catálogo. Cada raíz es una ruta absoluta (se acepta `~`),
`builtin:<nombre>` para un catálogo incluido en el paquete o `project:<ruta>` para
cargar, de forma explícita, un catálogo dentro del proyecto. En `catalog bind`, `project:` se resuelve contra el proyecto
indicado con `--project-root`, no contra el directorio desde el que se ejecuta. Las rutas relativas se
rechazan y una ruta inexistente impide arrancar (D-40). El `.env` del proyecto no fija
`SDLC_MANAGER_CATALOG_PATHS`, `SDLC_MANAGER_DATA_DIR`, `SDLC_MANAGER_DATABASE_URL` ni `SDLC_MANAGER_PROJECT_ROOT`;
solo cuentan si vienen del entorno del proceso, o del `.env` cuando
`SDLC_MANAGER_DOTENV_CATALOG=1` está en ese entorno (D-43). Cada raíz tiene `catalog.yaml` (`id`, `kind` `personal` u
`organization` con `organization_id`, `version`), `profiles/<id>.yaml`,
`steerings/<id>.md` y `skills/<name>/SKILL.md`. Mezclar ámbitos impide arrancar
(`CATALOG_REALM_MIXED`); use una instancia y una base por ámbito. El paquete incluye
un catálogo ficticio, `builtin:catalog-demo`. Solo los skills con
`metadata.status: approved` se publican como prompts (D-33):

```bash
uvx --from git+https://github.com/jorgesalazardev/SDLC-Manager@v0.1.0 sdlc-manager catalog validate --catalog-path builtin:catalog-demo
sdlc-manager catalog bind --project-root . --profile java-quarkus-gitlab --catalog-path builtin:catalog-demo
```

Recursos, prompts y errores: [docs/mcp-tools.md](docs/mcp-tools.md).

## Contexto de tarea

`get_task_context` reúne en una respuesta determinista y de solo lectura lo que aplica
a una tarea: el perfil vinculado, los steerings (`always`, `fileMatch` que coincidan,
`auto` cuyas palabras coincidan con la fase o la tarea, y los pedidos con
`include_manual`), las reglas, las prácticas, las experiencias, los skills y los gates
de la etapa. Solo usa contenido aprobado del ámbito activo y nunca devuelve rutas del
sistema de archivos. Si la respuesta supera `max_chars` (6.000 por defecto), omite por
prioridad y lo informa en `omitted`; las reglas `BLOCK` y los gates no se omiten. Para
hooks:

```bash
sdlc-manager context --project-root . --phase development --file src/app.py --format hook
```

La salida `hook` no supera su presupuesto: 2.400 caracteres por defecto, o `--max-chars`. Contrato completo: [docs/mcp-tools.md](docs/mcp-tools.md#contexto-de-tarea-spec-014).

## Exportación nativa a Kiro, Codex y Claude Code

`sdlc-manager export plan|apply|status|remove <kiro|codex|claude-code>` escribe el
catálogo aprobado del ámbito activo en los archivos que cada cliente carga solo:
steerings de Kiro en `~/.kiro` (reglas de ámbito, `--target global`) y en `<repo>/.kiro`
(perfil y reglas del proyecto), un bloque administrado en `AGENTS.md` o `CLAUDE.md`,
skills y un hook de contexto. Muestra el plan primero, no sobrescribe archivos ajenos ni
editados a mano (`EXPORT_CONFLICT`), detecta cambios por huella, rechaza otro ámbito
(`REALM_MISMATCH`) y `remove` restaura lo ajeno:

```bash
sdlc-manager export plan kiro --target global --catalog-path builtin:catalog-demo
sdlc-manager export apply kiro --target global --catalog-path builtin:catalog-demo --confirm-realm personal
sdlc-manager export apply codex --project-root . --catalog-path builtin:catalog-demo
```

Mapeo, seguridad y validación en un cliente real: [docs/native-export.md](docs/native-export.md).
Ningún cliente está validado aún con una sesión real.

## Modo desarrollo (desde un clon)

Para trabajar en el código de SDLC Manager. Los comandos se ejecutan desde la
raíz del repositorio (la carpeta que contiene `pyproject.toml`):

```bash
git clone https://github.com/jorgesalazardev/SDLC-Manager.git
cd SDLC-Manager
uv sync --frozen
uv run alembic upgrade head   # opcional: el servidor migra al arrancar
```

`alembic` usa la misma base que el servidor. La instalación crea únicamente el
esquema y la plantilla SDLC predeterminada; la memoria, los proyectos, las
historias y las evidencias comienzan vacíos. Un `.env` (ver `.env.example`) en el
directorio de trabajo puede definir las variables `SDLC_MANAGER_*`.

Para una comprobación manual del servidor:

```bash
uv run sdlc-manager
```

Este proceso queda esperando mensajes MCP. `stdout` pertenece al protocolo y
los logs se envían a `stderr`.

## Instalación con Docker

Requiere Docker.

```bash
cd /ruta/al/SDLC-Manager
docker build -t sdlc-manager:latest .
docker volume create sdlc-manager-data
```

Luego configure el cliente MCP usando el ejemplo Docker. El cliente iniciará
un contenedor por sesión y el volumen conservará la base SQLite:

```bash
docker run --rm -i \
  --network none \
  -v sdlc-manager-data:/app/data \
  sdlc-manager:latest
```

No ejecute ese comando en segundo plano para conectarlo al cliente; el cliente
debe administrarlo como un proceso `stdio`. La ejecución manual anterior sirve
únicamente para diagnóstico.

En Docker la base vive en el volumen `/app/data` (`SDLC_MANAGER_DATA_DIR=/app/data`): sin catálogo, `/app/data/sdlc_manager.db`; con catálogo, la subcarpeta del ámbito.

Para procesar un evento desde un Hook, script o pipeline:

```bash
printf '%s\n' '{"event_id":"22222222-2222-4222-8222-222222222222","event_type":"session_started","source_client":"pipeline","timestamp":"2026-11-15T00:00:00Z","context":{}}' \
  | uvx --from git+https://github.com/jorgesalazardev/SDLC-Manager@v0.1.0 sdlc-manager event process --stdin
```

En modo desarrollo, el mismo comando funciona con `uv run sdlc-manager event process --stdin`.
El CLI escribe la respuesta JSON en `stdout` y los logs en `stderr`. Sus códigos de salida están documentados en [docs/universal-cli-validation.md](docs/universal-cli-validation.md).

Para procesar el mismo evento usando Docker, puede ejecutar el comando desde
cualquier directorio una vez construida la imagen y creado el volumen:

```bash
printf '%s\n' '{"event_id":"22222222-2222-4222-8222-222222222222","event_type":"session_started","source_client":"pipeline","timestamp":"2026-11-15T00:00:00Z","context":{}}' \
  | docker run --rm -i --network none \
      -v sdlc-manager-data:/app/data \
      sdlc-manager:latest event process --stdin
```

Docker Compose está disponible para desarrollo local, pero no es necesario para conectar un cliente MCP:

```bash
docker compose run --rm sdlc-manager
```

Consulta [docs/docker.md](docs/docker.md) para persistencia y migraciones.

## Configuración MCP

Elija **una** de estas modalidades y configure el cliente que utilice. No
configure simultáneamente dos modalidades para el mismo cliente.

### Configuración con `uvx` (recomendada)

```json
{
  "mcpServers": {
    "sdlc-manager": {
      "command": "/ruta/absoluta/a/uvx",
      "args": [
        "--from",
        "git+https://github.com/jorgesalazardev/SDLC-Manager@v0.1.0",
        "sdlc-manager"
      ],
      "disabled": false
    }
  }
}
```

- `/ruta/absoluta/a/uvx` es la salida de `which uvx`. Use la ruta absoluta: las
  aplicaciones de escritorio (Kiro Crew, Claude Desktop) no heredan el `PATH`
  del shell y no encuentran `~/.local/bin`.
- No hace falta `--directory` ni clonar el repositorio: los recursos van en el
  paquete y la base está en el directorio de datos del usuario.
- Si el archivo ya tiene un `mcpServers`, agregue solo la entrada
  `"sdlc-manager": { ... }`; no pegue el bloque completo dentro de él.
- `sdlc-manager integrations install <proveedor>` escribe esta entrada por usted,
  con el mismo origen con el que ejecutó `uvx` (ver
  [Activación contextual e integraciones](#activación-contextual-e-integraciones)).

El ejemplo completo está en
[integrations/kiro/mcp.uvx.example.json](integrations/kiro/mcp.uvx.example.json).
Para Kiro Crew, vea [Kiro Crew](integrations/kiro/README.md#kiro-crew).

### Configuración nativa: modo desarrollo (desde un clon local)

Para probar cambios sin publicar una versión. Requiere el clon y `uv`:

```json
{
  "mcpServers": {
    "sdlc-manager": {
      "command": "/ruta/absoluta/a/uv",
      "args": [
        "run",
        "--directory",
        "/ruta/absoluta/a/SDLC-Manager",
        "--frozen",
        "sdlc-manager"
      ],
      "disabled": false
    }
  }
}
```

- `/ruta/absoluta/a/uv` es la salida de `which uv` y
  `/ruta/absoluta/a/SDLC-Manager` es la raíz del clon.
- `--directory` es necesario porque el cliente no lanza el proceso desde la
  raíz del repositorio y `uv` debe encontrar el proyecto. La base ya no depende
  del directorio de trabajo (ver [Datos locales](#datos-locales)).

El ejemplo completo está en
[integrations/kiro/mcp.native.example.json](integrations/kiro/mcp.native.example.json).

### Configuración Docker

Use esta modalidad cuando el cliente deba ejecutar el servidor sin instalar
Python ni las dependencias del proyecto:

```json
{
  "mcpServers": {
    "sdlc-manager": {
      "command": "docker",
      "args": [
        "run", "--rm", "-i", "--network", "none",
        "-v", "sdlc-manager-data:/app/data",
        "sdlc-manager:latest"
      ],
      "disabled": false
    }
  }
}
```

El ejemplo completo está en
[integrations/kiro/mcp.docker.example.json](integrations/kiro/mcp.docker.example.json).

### Otros clientes

Las configuraciones e instrucciones específicas están disponibles en:

- [Kiro](integrations/kiro/README.md)
- [Codex](integrations/codex/README.md)
- [OpenCode](integrations/opencode/README.md)
- [Claude Code](integrations/claude-code/README.md)

Conectar el servidor permite descubrir herramientas, pero no activa
invocaciones automáticas. Los Hooks, plugins o scripts explícitos deben decidir
cuándo llamar cada herramienta.

### Activación contextual e integraciones

El instalador revisa e instala una integración para un proyecto. Con `uvx`:

```bash
SDLC="uvx --from git+https://github.com/jorgesalazardev/SDLC-Manager@v0.1.0 sdlc-manager"
$SDLC integrations list --project-root /ruta/al/proyecto
$SDLC integrations plan kiro claude-code --project-root /ruta/al/proyecto
$SDLC integrations install kiro --project-root /ruta/al/proyecto --project-id UUID_DEL_PROYECTO
$SDLC integrations status --project-root /ruta/al/proyecto
```

En modo desarrollo, reemplace `$SDLC` por `uv run sdlc-manager` desde la raíz del clon.

El comando que el instalador escribe en la configuración MCP y en los hooks
depende de cómo se ejecutó (SPEC-017):

- Desde `uvx` (o un wheel): `/ruta/absoluta/a/uvx --from <mismo origen> sdlc-manager`.
  El origen sale de los metadatos de instalación (PEP 610): una etiqueta git, un
  commit, un wheel local o `sdlc-manager==<versión>`. Nunca incluye credenciales.
- Desde un clon: `/ruta/absoluta/a/uv --project <clon> run --frozen sdlc-manager`.

Para instalar la superficie automatica completa de un proveedor en un
proyecto, revisar primero el plan y luego usar:

```bash
$SDLC init codex \
  --project-root /ruta/al/proyecto \
  --project-id UUID_DEL_PROYECTO
```

`init` configura MCP y hooks o plugins del proveedor en alcance de proyecto.
Excepción: **Kiro** registra el servidor MCP en la configuración global
`~/.kiro/settings/mcp.json`, porque Kiro Crew no carga servidores de proyecto y
el servidor no depende del proyecto; el hook sigue siendo del proyecto. Si
existe una entrada `sdlc-manager` en `<proyecto>/.kiro/settings/mcp.json` o en la
copia propia de Crew (`~/.kiro/crew/mcp.json`), el instalador lo advierte y no
toca esos archivos. MCP expone herramientas, mientras los hooks y plugins
invocan el CLI para entregar recomendaciones automaticamente.

El instalador crea únicamente recursos propios de SDLC Manager, conserva las
entradas ajenas, genera backups cuando modifica archivos y permite retirar
selectivamente una integración. Una entrada `sdlc-manager` escrita por otra
versión (por ejemplo la del modo desarrollo) se actualiza conservando claves
como `autoApprove` y el estado `disabled`; los hooks propios de Claude Code
también se actualizan; una entrada con ese nombre que no lance SDLC Manager se
rechaza.

```bash
$SDLC integrations uninstall kiro --project-root /ruta/al/proyecto
$SDLC integrations uninstall kiro --scope user   # retira también la entrada MCP global
```

La activación depende del mecanismo real del proveedor. El servidor MCP no se
mantiene levantado como daemon: el cliente lo inicia como proceso `stdio`.
Consulta [la validación del Engineering Companion](docs/engineering-companion-validation.md)
antes de habilitar hooks o plugins.

## Ejemplo de uso

1. Invocar `create_project` y `create_user_story` para preparar datos locales.
2. Invocar `get_applicable_rules` con `event=file_changed` y los archivos del
   cambio; las reglas aplicables provienen del `knowledge pack` activo.
3. Invocar `evaluate_gate` en `task_completion`.
4. Registrar cada evidencia requerida con `register_evidence`.
5. Verificarla mediante `verify_evidence` y repetir la evaluación.
6. Consultar `get_sdlc_workflow` para revisar etapas y gates del proyecto.

## Pruebas y calidad

```bash
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run mypy src
```

La prueba de distribución (wheel más `uvx` real) es opcional: `SDLC_MANAGER_RUN_DIST_TESTS=1 uv run pytest tests/integration/test_distribution_uvx.py`.

La suite cubre el motor de políticas, persistencia SQLite, aislamiento por proyecto, ciclo de evidencias, memoria de experiencias e invocaciones MCP en memoria y por `stdio`.

## Documentación

- [Arquitectura](docs/architecture.md)
- [Motor de políticas](docs/policy-engine.md)
- [Herramientas MCP](docs/mcp-tools.md)
- [Validación del Event Processor](docs/event-processor-validation.md)
- [Validación del CLI universal](docs/universal-cli-validation.md)
- [Validación del Engineering Companion](docs/engineering-companion-validation.md)
- [Validación de Workflow Enforcement](docs/workflow-enforcement-validation.md)
- [Docker](docs/docker.md)
- [CI con GitHub Actions](docs/ci.md)
- [Roadmap](docs/roadmap.md)
- [Spec de arquitectura de conocimiento](.sdd/specs/knowledge-architecture/requirements.md)
- [Spec de distribución con uvx (SPEC-017)](.sdd/specs/uvx-distribution/requirements.md)
- [Exportación nativa (SPEC-015)](docs/native-export.md)
- [AGENTS.md](AGENTS.md)

## Limitaciones del MVP

- No incluye embeddings ni búsqueda semántica.
- No integra gestores de trabajo externos, producción, servicios cloud ni autenticación externa.
- La aprobación de evidencias es local y requiere una llamada explícita.
- Las prácticas requieren revisión explícita y no producen bloqueos por sí mismas.
- Los clientes reales no fueron ejecutados en este entorno; las integraciones
  se validaron con contratos, procesos falsos y filesystem temporal.
- Los paquetes de conocimiento de demostración contienen únicamente datos ficticios.

## Seguridad

El servidor no ejecuta comandos desde YAML, no lee rutas arbitrarias, no modifica código mediante herramientas MCP, no realiza llamadas externas y no registra secretos. Las decisiones se almacenan con su evaluación y las evidencias mantienen su estado de verificación.

