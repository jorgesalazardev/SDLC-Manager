# Visión: SDLC Manager como compañero de ingeniería

Fecha: 8 de diciembre de 2026. Documentos relacionados: [épica SPEC-011](../.sdd/specs/sdlc-companion-direction/requirements.md), [roadmap](roadmap.md) y [ADR 0013 a 0017](../.sdd/adrs/README.md).

Este documento es la fuente de los **hechos verificados**, de las **capacidades de los clientes** y del **registro de decisiones**. Las specs y los ADR enlazan aquí en lugar de repetirlos.

## 1. Propósito

SDLC Manager debe ser **una única fuente de verdad** para conducir el SDLC de los proyectos del mantenedor y recordar, entre sesiones y clientes de IA: preferencias de stack, steerings (reglas que el agente debe seguir), skills (procedimientos), hooks (cuándo se activa algo) y gates (qué bloquea).

Hoy es un servidor MCP de gobernanza con 21 herramientas, motores deterministas y un procesador de eventos. Funciona, pero no tiene el concepto de "este proyecto usa Quarkus, Panache y GitLab CI" ni lo entrega al agente en el momento correcto.

Objetivo de diseño: dada una tarea (proyecto, fase, archivos), entregar en una sola respuesta determinista el perfil, los steerings, las reglas, los skills y los gates que aplican, y exportar esos mismos contenidos en el formato nativo de cada cliente para que funcionen aunque el MCP no esté conectado.

## 2. Estado actual verificado

Contrastado con el código de `main` (commit `eadeff6`, 2026-12-10), que incluye la PR #24 y las PR de Dependabot #27 y #28 fusionadas.

| Hecho | Evidencia |
|---|---|
| El nombre del evento de archivo no es canónico: el enum usa `file_changed` y las reglas YAML `file_change`. `get_applicable_rules` no normaliza. | `domain/enums.py:54`, `knowledge/rules/demo/forms.yaml:7`, `engines/policy_engine.py:121-123`. Reproducido: `event="file_change"` devuelve `DEMO-001`; `event="file_changed"` devuelve `[]`. El error es parcial: `process_sdlc_event`, el CLI y `get_applicable_practices` sí traducen (`event_processor.py:267-269`, `mcp/server.py:205`, `sdlc_service.py:551-556`). El README (línea 277) pide `file_change`. **D-01 aceptada: canónico `file_changed`.** |
| Los errores de dominio llegan al cliente MCP como error genérico. | Reproducido: `Error executing tool get_sdlc_workflow`. Los errores propios heredan de `ValueError`, no de `ToolError` del SDK. |
| Clases grandes. | `SdlcService`: 593 líneas; `installer.py`: **1.045** líneas (el diagnóstico previo decía más de 1.100). |
| Ningún cliente está validado de punta a punta. | `docs/framework-architecture-audit.md`: Kiro y Codex `PARTIAL`; OpenCode y Claude Code `NOT TESTED`. Sin adaptador de CI. En Kiro un hook real produjo la recomendación, pero no se confirmó que el agente la recibiera. |
| No existe perfil de stack. | `Project` solo tiene `name`, `description` y `workflow_id` (`domain/models.py:20-26`). `MemoryType.PREFERENCE` y `technology` son texto libre. |
| Documentación pesada. | 7.396 líneas `.md` contra 5.770 de `src/`. |
| Sin licencia. | No existe `LICENSE*` ni campo `license` en `pyproject.toml`. |
| `.sdd/backups` versionado. | 3 archivos; el manifiesto contiene una ruta absoluta de la máquina del autor. |
| Transporte `stdio` propio con atributo privado. | `mcp/stdio_transport.py:72` usa `server._lowlevel_server`; el SDK 2.3.0 ofrece `MCPServer.run(transport="stdio")`. Retirado en SPEC-016; D-09 aceptada tras la validación en Kiro Crew el 2026-12-13. |
| Solo herramientas MCP. | `mcp/server.py`: 21 `@server.tool()`, 0 recursos, 0 prompts. |
| ADR duplicados. | `.sdd/adrs/` (0001 a 0012) es el canónico: lo referencian `traceability.yaml`, las `spec.yaml` y `AGENTS.md`. `docs/adr/` (0001 a 0006) tiene redacción distinta. No se corrige en esta rama. |
| El procesador de eventos guarda los errores reintentables como eventos procesados. | `application/services/event_processor.py:71-80`: `except Exception` devuelve `ERROR` / `PROCESSING_ERROR` reintentable sin log y `_persist` lo guarda. Reproducido el 2026-12-10 en `feat/spec-012-mcp-foundation-fixes`: primera llamada `ERROR`, reintento `DUPLICATE`. Corregido en SPEC-016. |
| No hay transacción por caso de uso: cada llamada a un repositorio confirma su sesión. | `infrastructure/database/db.py:43-53`. Reproducido el 2026-12-10: `customize_sdlc_workflow` con un gate sin `name` responde `INTERNAL_ERROR` y deja un workflow `DRAFT` derivado huérfano (`workflow_service.py:106-138` en la rama de SPEC-012). Corregido en SPEC-016. |

## 3. Casos de uso

- **CU-1. Tarea en un proyecto Quarkus.** El agente llama a `get_task_context` con la fase `development` y recibe el perfil, el steering de convenciones REST que coincide con `**/*Resource.java`, las reglas y los skills aplicables.
- **CU-2. Trabajo diario en Kiro Crew (organización).** `sdlc-manager export kiro` deja las reglas de ámbito en `~/.kiro/` y las del proyecto en `<repo>/.kiro/`; el agente funciona con esos archivos aunque el MCP no esté conectado, y `get_task_context` agrega reglas, gates y memoria cuando lo está. Es el campo de pruebas principal.
- **CU-3. Proyecto personal en Codex.** `sdlc-manager export codex` genera un bloque administrado en `AGENTS.md`, skills en `.agents/skills/` y un hook de inicio de sesión con contexto compacto.
- **CU-4. Cierre con gate.** `task_completed` evalúa reglas y evidencias. Las evidencias automáticas quedan `PENDING`; solo una persona las pasa a `VERIFIED`. `BLOCK` solo donde el cliente permite enforcement y tras una prueba real.
- **CU-5. Preferencia nueva sin mezclar ámbitos.** "En proyectos personales siempre uso Testcontainers" se aprueba y se publica en el catálogo **personal**. Lo de la organización nunca llega a un repositorio personal ni al revés.

## 4. Alcance

Dentro: catálogo por ámbito (perfil, steerings, skills); recursos y prompts MCP y `get_task_context`; exportación nativa a Kiro, Codex y luego Claude Code; prerrequisitos técnicos; validación de punta a punta, Kiro primero.

Fuera:
- **OpenCode:** en pausa, no se elimina (ADR 0016).
- **HTTP y autenticación:** fuera de alcance (D-02 aceptada: solo `stdio`).
- Servicios remotos, telemetría y bases distintas de SQLite.
- Ejecución de código desde steerings o skills dentro del servidor; selección de reglas con LLM.
- Contenido o información interna de la organización en este repositorio.
- Aprobación automática de evidencias o steerings.

## 5. Capacidades de los clientes (verificadas el 8 de diciembre de 2026)

| Capacidad | Kiro (IDE, CLI) y Kiro Crew | Codex | Claude Code |
|---|---|---|---|
| Steerings | `.kiro/steering/*.md`, front matter `inclusion: always`, `fileMatch`, `manual`, `auto` (primera línea). `AGENTS.md` siempre se incluye, sin modos | `AGENTS.md` de la raíz al directorio actual; 32 KiB combinados por defecto | `CLAUDE.md`; lee `AGENTS.md` solo si no hay `CLAUDE.md`; `.claude/rules/` con `paths:` |
| Modos de inclusión | CLI V3: los cuatro. CLI V1/V2: solo `always` se carga solo | n/a | n/a |
| Skills `SKILL.md` | Kiro: `.kiro/skills/` (workspace) y `~/.kiro/skills/` (global). Crew además tiene los suyos en `~/.kiro/crew/skills/` | `.agents/skills/` | `.claude/skills/` |
| Hooks | Kiro: `.kiro/hooks/*.json` (`v1`), `SessionStart`, `PromptSubmit`, `PreToolUse` (puede bloquear), `PostToolUse`, `PostFileSave`. Crew: `~/.kiro/crew/hooks.json` y scripts en `~/.kiro/hooks`; los hooks de proyecto no se ejecutan | `.codex/hooks.json`; cada hook se confía por huella; `additionalContext` 2.500 tokens por defecto | Hooks documentados (SPEC-010) |
| Herramientas MCP | Sí (Crew: desde su panel de MCP) | Sí | Sí |
| Recursos MCP | Kiro: menú `#`, los inicia la persona. Crew: `NOT_VERIFIED` | Solo el modelo (`list_mcp_resources`, `read_mcp_resource`) | `@servidor:uri` (terceros) |
| Prompts MCP | Kiro: menú `#`. Crew: `NOT_VERIFIED` | **No soportados** (terceros) | `/mcp__servidor__prompt` (terceros) |
| Agentes personalizados | No cargan steerings ni skills sin `resources` | n/a | n/a |

Consecuencias:
1. Las **herramientas** son la única superficie MCP común a los tres clientes: `get_task_context` es una herramienta.
2. Los **prompts** no son vía principal de skills (Codex no los consume): los skills viajan como archivos `SKILL.md`.
3. La carga automática depende de archivos exportados y hooks, no de recursos ni prompts.

**Kiro en el trabajo (D-06 aceptada: IDE-like, "Kiro Crew"):** Jorge usa en el trabajo una aplicación con ventana que llama **Kiro Crew**, parecida al Kiro IDE pero más orientada a RAG, MCPs y memoria persistente, y la atribuye a Amazon; se conecta a través de un gateway de la organización. Se trata la superficie como IDE: los modos `fileMatch`, `manual` y `auto` aplican. El respaldo compatible con el CLI (steerings críticos con `inclusion: always`) queda como opción. Detalle y fuentes en la sección 5.1.

Fuentes oficiales: [Kiro steering](https://kiro.dev/docs/steering/), [Kiro hooks](https://kiro.dev/docs/hooks/), [Kiro hook types](https://kiro.dev/docs/hooks/types/), [Kiro skills](https://kiro.dev/docs/skills/), [Kiro Crew steering](https://kiro.dev/docs/crew/capabilities/steering/), [Kiro Crew skills](https://kiro.dev/docs/crew/capabilities/skills/), [Kiro Crew hooks](https://kiro.dev/docs/crew/capabilities/hooks/), [Kiro Crew backends](https://kiro.dev/docs/crew/features/agent-backends/), [Codex AGENTS.md](https://learn.chatgpt.com/docs/agent-configuration/agents-md), [Codex skills](https://learn.chatgpt.com/docs/build-skills.md), [Codex hooks](https://developers.openai.com/codex/hooks), [Claude Code memoria](https://code.claude.com/docs/en/memory), [Claude Code skills](https://code.claude.com/docs/en/skills). Terceros (`NOT_VERIFIED`): [harnessnotes.com/mcp](http://harnessnotes.com/mcp), [canimcp.dev/client/codex](https://canimcp.dev/client/codex/), [issue kiro-cli #10794](https://github.com/kirodotdev/Kiro/issues/10794).

### 5.1 Kiro Crew: hallazgos (fuentes oficiales, revisadas el 8 de diciembre de 2026)

| Tema | Hallazgo | Fuente |
|---|---|---|
| Producto | Espacio de trabajo de desarrollo persistente y de código abierto (Apache-2.0), publicado por AWS el 4 de agosto de 2026; nació como proyecto interno de Amazon. Usa Kiro CLI como motor por defecto vía ACP; tiene app de escritorio, dashboard web y CLI | [anuncio](https://kiro.dev/blog/introducing-kiro-crew/), [repositorio](https://github.com/kirodotdev/kirocrew) |
| Steerings de proyecto | `<proyecto>/.kiro/steering/*.md` se hereda en cada sesión lanzada desde ese workspace; la lista del panel muestra el modo de inclusión de cada archivo | [Crew steering](https://kiro.dev/docs/crew/capabilities/steering/) |
| Steerings adicionales | Cada carpeta de sesión puede agregar hasta 16 directorios de steering (`~` permitido); se suman al steering de proyecto, agente y crewmate | [Crew steering](https://kiro.dev/docs/crew/capabilities/steering/) |
| Steerings globales | `~/.kiro/steering/` es la fuente de usuario y `<proyecto>/.kiro/steering/` la de workspace (código). La regla general de Kiro: si hay conflicto, gana el workspace | [issue Crew #3551](https://github.com/kirodotdev/KiroCrew/issues/3551), [Kiro steering](https://kiro.dev/docs/steering/) |
| Skills | Propios de Crew en `~/.kiro/crew/skills/<name>/SKILL.md`: siempre activos, bajo demanda (índice con `skill_search`) o por disparador. Crew también resuelve `<proyecto>/.kiro/skills/` | [Crew skills](https://kiro.dev/docs/crew/capabilities/skills/), [issue Crew #3551](https://github.com/kirodotdev/KiroCrew/issues/3551) |
| Hooks | Configuración propia en `~/.kiro/crew/hooks.json`; desde Crew 0.12.0 también ejecuta scripts de `~/.kiro/hooks`. Disparadores: `AgentSpawn`, `UserPromptSubmit`, `PreToolUse`, `PostToolUse`, `Stop`. Los eventos de archivo (`FileCreated`, `FileEdited`, `FileDeleted`) se guardan pero **no se disparan**. Los hooks declarados por el agente de un proyecto se ejecutan solo si la persona los activa para esa carpeta | [Crew hooks](https://kiro.dev/docs/crew/capabilities/hooks/) |
| MCP | Panel Customize → MCP Servers; servidores añadidos desde el panel en `~/.kiro/crew/mcp.json`; lee `~/.kiro/settings/mcp.json` (global de Kiro) sin modificarlo. Servidores de proyecto: no se cargan de forma automática (decisión de confianza pendiente) | [Crew MCP](https://kiro.dev/docs/crew/capabilities/mcp-tools/), [issue Crew #3551](https://github.com/kirodotdev/KiroCrew/issues/3551) |
| Memoria persistente | Seis capas: preferencias, proyectos, historial reciente, memoria semántica (SQLite + FAISS opcional, búsqueda híbrida), memoria episódica y lecciones aprendidas. Archivos en `~/.kiro/crew/workspace/memory/`. Se inyecta en cada sesión nueva | [Crew memory](https://kiro.dev/docs/crew/features/memory/) |
| RAG (Knowledge Library) | Biblioteca curada: archivos, carpetas, páginas web o Amazon Bedrock Knowledge Base; fragmenta e indexa; búsqueda con `local_knowledge_search` (palabras clave, grafo y vectores) con citas | [Crew knowledge](https://kiro.dev/docs/crew/features/knowledge/) |

Pendiente de verificar:
- Que la aplicación instalada por Jorge sea este producto Kiro Crew y qué versión tiene.
- Si Crew aplica los modos `fileMatch`, `manual` y `auto` igual que el IDE (`NOT_VERIFIED`; lo confirma la comprobación d de SPEC-015).
- Supuesto: el gateway de la organización solo afecta el enrutamiento del modelo, no los formatos `.kiro/`.

**Memoria de Crew frente a SDLC-Manager [PROPUESTA]:** no duplicar la memoria conversacional de Crew (preferencias de estilo, historial, lecciones personales), que Crew mantiene sola y vive en el perfil de usuario. SDLC-Manager conserva memoria de **ingeniería con estado y evidencia**: experiencias aprobadas, evidencias `VERIFIED/REJECTED` y gates, separada por ámbito (D-08). Se entregan como archivos exportados o por `get_task_context`; no se escribe en `~/.kiro/crew/`. Para RAG, una opción es registrar el catálogo exportado como carpeta de la Knowledge Library, siempre con confirmación manual y solo en el ámbito correspondiente; queda pendiente de validar.

## 6. Orden de validación (confirmado)

1. Kiro (Kiro Crew) en el trabajo. 2. Codex en proyectos personales. 3. Claude Code cuando exista licencia. 4. OpenCode en pausa.

## 7. Registro de decisiones

| ID | Decisión | Estado | Resolución |
|---|---|---|---|
| D-01 | Nombre canónico del evento de archivo | **Aceptada** (Jorge, 2026-12-08) | `file_changed`; `file_change` es alias obsoleto. |
| D-02 | Transporte | **Aceptada** (Jorge, 2026-12-08) | Solo `stdio`; HTTP y autenticación fuera de alcance. |
| D-03 | Dónde viven los steerings | **Aceptada** (Jorge, 2026-12-08) | Catálogo central por ámbito (organización o personal), exportado a cada repositorio. |
| D-08 | Herencia de preferencias personales hacia el trabajo | **Aceptada** (Jorge, 2026-12-08) | La instancia de trabajo nunca hereda preferencias personales. |
| D-04 | Licencia | Pendiente | Decidir antes de publicar o aceptar contribuciones. |
| D-05 | Dependabot | **Resuelta** (fusionada, 2026-12-10) | La PR #26 se cerró; la #27 (github-actions) y la #28 (pip, reemplaza a la #26) se fusionaron en `main`, junto con la PR #24. |
| D-06 | Superficie de Kiro Crew en el trabajo | **Aceptada: IDE-like (Kiro Crew)** (Jorge, 2026-12-08) | Aplicación con ventana; aplican los modos `fileMatch`, `manual` y `auto`. El respaldo compatible con el CLI es opcional. Versión instalada aún por registrar. |
| D-07 | Cierre de SPEC-010 | Pendiente | Tareas 2, 4, 7 y 8 abiertas. |
| D-09 | Retirar el transporte `stdio` propio | Aceptada (2026-12-13) | Validado por Jorge en Kiro Crew 0.15.0 con `MCPServer.run("stdio")`: servidor en línea con 21 herramientas, flujo de 10 llamadas sin cuelgues ni desconexiones y errores en JSON estructurado. Retirado en SPEC-016. |
| D-10 | Formato del error MCP | **Aceptada** (Jorge, 2026-12-10) | Resultado `isError` con texto JSON `{"error_code", "message", "retryable"}` (implementado en SPEC-012, `mcp/errors.py`). |
| D-11 | Promover prácticas aprobadas a steerings | Pendiente | Fuera del MVP. |
| D-12 | Herencia entre perfiles (`extends`) | Pendiente | Fuera del MVP. |
| D-13 | Ubicación del catálogo personal | Pendiente | Lo decide el mantenedor. |
| D-14 | Skills que referencian steerings por id | Pendiente | Recomendado no en el MVP. |
| D-15 | `$ARGUMENTS` en el cuerpo de skills | Pendiente | No usarlo en el MVP. |
| D-16 | Skills iniciales | Pendiente | Los define el mantenedor. |
| D-17 | `project_id` obligatorio u opcional | Pendiente (recomendación implementada en SPEC-014) | Opcional: sin valor, `get_task_context` y `context` usan el `project_id` de `.sdlc-manager/config.json` del proyecto de la instancia; sin él, `INVALID_ARGUMENT`. Falta confirmarlo. |
| D-18 | Fases válidas | Pendiente (recomendación implementada en SPEC-014) | Códigos de etapa del workflow del proyecto más valores de `SdlcEventType`; otra fase: `INVALID_ARGUMENT` con la lista válida. Si la fase es un evento, no hay gates. Falta confirmarlo. |
| D-19 | Presupuesto de contexto por cliente | Pendiente (valores iniciales implementados en SPEC-014) | 6.000 caracteres para la herramienta MCP y 2.400 para `--format hook` (Kiro CLI V3 guarda en archivo más de 3.000); `max_chars` entre 500 y 20.000. Ajustar tras validar en Kiro Crew y Codex (SPEC-015). |
| D-20 | Tomar el control de `tech.md` de Kiro | Pendiente | Recomendado no. |
| D-21 | Referencias `#[[file:...]]` en steerings | Pendiente | Pasarlas tal cual solo a Kiro. |
| D-22 | `PreToolUse` para `BLOCK` | Pendiente | Fuera del MVP. |
| D-23 | Dónde se guarda la evidencia del trabajo antes de sanitizarla | Pendiente | Solo en esa máquina. |
| D-24 | Alcance de la prueba de `BLOCK` | Pendiente | Una regla ficticia por cliente. |
| D-25 | Resultados del procesador de eventos que cuentan para la idempotencia | **Aceptada** (Jorge, 2026-12-10) | SPEC-016: todos salvo `ERROR` reintentable, que no se guarda para que el reintento lo vuelva a procesar. |
| D-26 | Error por datos inválidos en `customize_sdlc_workflow` | **Aceptada** (Jorge, 2026-12-10) | SPEC-016: `INVALID_ARGUMENT` con el campo y la posición, antes de la primera escritura. |
| D-27 | Etiqueta git de la distribución con `uvx` (fase 1) | Pendiente | SPEC-017: crear `v0.1.0` tras el merge; hoy no hay etiquetas. |
| D-28 | Base existente del modo desarrollo (`<clon>/data`) | Pendiente | SPEC-017: sin migración automática; copiarla o usar `SDLC_MANAGER_DATABASE_URL`. |
| D-29 | Escribir la copia propia de Kiro Crew (`~/.kiro/crew/mcp.json`) | Pendiente | SPEC-017: recomendado no; solo advertir. |
| D-30 | Publicar en PyPI (`uvx sdlc-manager@latest`) | Pendiente | SPEC-017 fase 2: requiere D-04 y D-31; Trusted Publishing. |
| D-31 | Paquete `integrations` en la raíz de `site-packages` | Pendiente | SPEC-017: moverlo dentro de `sdlc_manager` antes de PyPI. |
| D-32 | Prueba de distribución con `uvx` en CI | Pendiente | SPEC-017: recomendado como job aparte. |
| D-33 | Estado de revisión de un skill | **Aceptada, cambiada** (Jorge, 2026-12-16) | SPEC-013: `metadata.status` (campo estándar de Agent Skills). Solo `approved` se publica en el índice `sdlc://catalog`, `prompts/list` y `prompts/get`; un skill sin estado se carga pero no se publica (`catalog validate` lo cuenta en `skills_without_status`), igual que `draft` y `rejected`. |
| D-34 | Selección de `manual` y `auto`, y filtros `applies_to` | Pendiente (propuesta) | SPEC-013: solo si se piden por id o `name`; si no, quedan disponibles bajo demanda. Una lista no vacía exige que el contexto traiga el valor. |
| D-35 | Semántica del glob de `fileMatchPattern` | Pendiente (propuesta) | SPEC-013: `*` no cruza `/`, `**` sí, `{a,b}` alterna; sin `/` solo la raíz. Presupuesto de 64 alternativas aplicado durante la expansión: si se supera, el steering se rechaza al cargar (`INVALID_PATTERN` en `catalog validate` y al arrancar), sin recortes silenciosos. Contrastar con Kiro en SPEC-015. |
| D-36 | Error de recurso o prompt MCP inexistente | Pendiente (propuesta) | SPEC-013: error de protocolo `-32602` con el JSON de D-10 (`CATALOG_NOT_FOUND`) en el mensaje. |
| D-37 | Catálogo inválido y valor por defecto | Pendiente (propuesta) | SPEC-013: un catálogo inválido o una raíz inexistente impiden arrancar, sin buscar alternativas (D-40); sin `SDLC_MANAGER_CATALOG_PATHS` no hay catálogo (D-13 sigue abierta). |
| D-38 | Formato de la vinculación proyecto-perfil | Pendiente (propuesta) | SPEC-013: clave `catalog` con `profile_id`, `kind` y `organization_id` en `.sdlc-manager/config.json`; no se re-vincula a otro ámbito. |
| D-39 | Base de datos por ámbito y marca de ámbito | **Aceptada** (Jorge, 2026-12-16) | SPEC-013: la base predeterminada de cada ámbito vive en su subcarpeta (`<datos>/personal/`, `<datos>/organization/<id>/`). Cada base guarda la identidad del ámbito en `TAMBITOALMACEN` (migración `0005`). La comprobación y la adopción son atómicas (`BEGIN IMMEDIATE` en SQLite) y ocurren antes de migrar o escribir, en el servidor MCP, el CLI de eventos y hooks y en Alembic ejecutado directamente (`migrations/env.py`). Otra identidad: `STORAGE_REALM_MISMATCH`, sin modificar la base; nunca se reasigna. También protege una `SDLC_MANAGER_DATABASE_URL` explícita. Una base sin marca la adopta, con aviso, la primera identidad que la abre, solo si el operador la apunta o está en la propia ruta del ámbito: abrir no es buscar, nunca se busca ni se mueve la base antigua. |
| D-40 | Rutas del catálogo | **Aceptada** (Jorge, 2026-12-16) | SPEC-013: cada entrada de `SDLC_MANAGER_CATALOG_PATHS` (y `--catalog-path`) es una ruta absoluta (se expande `~`), `builtin:<nombre>` (siempre el recurso distribuido) o `project:<ruta>` (opt-in explícito, solo dentro de la raíz del proyecto, también después de resolver enlaces simbólicos). Una ruta relativa se rechaza con `CATALOG_INVALID`; una ruta que no existe falla (`ROOT_NOT_FOUND`) sin buscar en otro lado. |
| D-41 | Carga del catálogo en dos fases | **Aceptada** (Jorge, 2026-12-16) | SPEC-013: fase 1 lee solo los `catalog.yaml` de todas las raíces y valida el ámbito (mezcla: `CATALOG_REALM_MIXED` aunque haya contenido inválido); fase 2 abre perfiles, steerings y skills. Ningún contenido se abre antes de validar todos los manifiestos. |
| D-42 | Identidad de una ejecución sin catálogo | **Aceptada** (Jorge, 2026-12-16) | SPEC-013: sin catálogo la identidad es `sin-catalogo`; nunca se asume `personal`. Conserva la ruta predeterminada de siempre (`<datos>/sdlc_manager.db`), así que una base antigua sin marca en esa ruta la adopta `sin-catalogo`. |
| D-43 | Catálogo y ámbito fuera del `.env` del proyecto | **Aceptada** (Jorge, 2026-12-16) | SPEC-013: `SDLC_MANAGER_CATALOG_PATHS`, `SDLC_MANAGER_DATA_DIR`, `SDLC_MANAGER_DATABASE_URL` y `SDLC_MANAGER_PROJECT_ROOT` se leen solo del entorno del proceso o de los argumentos del CLI. El `.env` del proyecto los ignora, salvo que `SDLC_MANAGER_DOTENV_CATALOG=1` esté en el entorno del proceso; si esa variable viene en el propio `.env`, no cuenta. Así el catálogo efectivo no depende del directorio desde el que arranca el proceso. |
| D-44 | Coincidencia `auto` por términos en el contexto de tarea | Pendiente (propuesta implementada) | SPEC-014: además de pedirlo por id o `name` (D-34), un steering `auto` se incluye si alguna palabra de `phase` o `task` coincide con su `name`, `description` o `tags`: minúsculas, sin acentos, 3 o más caracteres y sin palabras vacías comunes en español e inglés. Sin términos, el selector de SPEC-013 no cambia. |
| D-45 | Skills en el contexto de tarea | Pendiente (propuesta implementada) | SPEC-014: solo skills `approved`, pedidos por nombre en `include_manual` o con términos comunes con la tarea (misma regla que D-44). Se entrega el cuerpo como `prompt`, sin interpolar; `version` sale de `metadata.version`. |
| D-46 | Prioridades complementarias y medida del presupuesto | Pendiente (propuesta implementada) | SPEC-014: las reglas que no bloquean van con las prácticas; los steerings pedidos en `include_manual` van con `fileMatch`. `max_chars` mide el JSON compacto. Las reglas `BLOCK` y los gates nunca se omiten: si solos superan el presupuesto, advertencia `BUDGET_EXCEEDED`. |
| D-47 | Perfil del contexto y proyecto vinculado | Pendiente (propuesta implementada) | SPEC-014: el perfil sale de la vinculación del proyecto de la instancia solo si es del mismo ámbito y su `project_id` coincide con el pedido; si no, advertencia `PROFILE_PROJECT_MISMATCH` (otro proyecto), `PROFILE_PROJECT_UNVERIFIED` (la configuración no declara `project_id`), `INVALID_ARGUMENT` (`project_id` no UUID) o `PROFILE_NOT_BOUND`. La herramienta MCP no acepta una raíz de proyecto (D-43). |
| D-48 | Experiencias en el contexto de tarea | Pendiente (propuesta implementada) | SPEC-014: hasta 5 experiencias aprobadas del componente inferido de los archivos (`infer_component`), las más recientes primero; sin componente, ninguna. Prácticas solo globales y del proyecto (sin actor ni organización, D-08). |
| D-49 | Reparto entre el destino global y el workspace de Kiro | Pendiente (propuesta implementada) | SPEC-015: global (`~/.kiro` o `$KIRO_HOME`) recibe steerings aprobados sin filtro de perfil, skills y hook; workspace recibe perfil y steerings del perfil. La opción `--include-global-content` opta explícitamente por incluir reglas, skills y hook globales dentro del repo cuando no se instala el destino global. Un home global queda vinculado al primer ámbito explícitamente confirmado y conserva esa vinculación tras retirar exportaciones. |
| D-50 | Manifiesto, conflictos y retiro de la exportación | Pendiente (propuesta implementada) | SPEC-015: manifiesto por destino con huellas administradas y ámbito; recibo local privado verifica que el manifiesto no fue editado fuera del exportador. Falta o discrepancia: conflicto sin escritura. Backups se verifican antes de restaurar; las ediciones ajenas observadas impiden restaurar el archivo completo. Nunca se elimina un archivo preexistente. |
| D-51 | Hook de contexto exportado | Pendiente (propuesta implementada) | SPEC-015: comando del PATH del cliente verifica identidad del ámbito y catálogo esperado antes de acceder a almacenamiento; fase validada, --no-hooks opcional. Kiro SessionStart en destino global; Codex SessionStart en .codex/hooks.json; Claude Code usa el hook existente de integrations. Sin sesión real, NOT_VERIFIED. |
| D-52 | Degradaciones de Codex y Claude Code | Pendiente (propuesta implementada) | SPEC-015: Codex fileMatch es una sección orientativa siempre cargada, no activación condicional; manual usa skill con invocación explícita y auto un skill invocable por el modelo. Claude usa .claude/rules/ con paths: y metadata de invocación manual cuando corresponde. Fases y scripts no traducidos se informan como degradación. |
| D-53 | Primitivas de escritura y el instalador | Pendiente (propuesta implementada) | SPEC-015: módulo nuevo `infrastructure/export/primitives.py`; `IntegrationInstaller` no se toca (tarea 1: sin cambiar el instalador). Unificarlos queda para después de la validación real. |
| D-54 | Bloque de Claude Code | Pendiente (propuesta implementada) | SPEC-015: siempre `CLAUDE.md` con marcadores propios (`sdlc-manager-export`), distintos de los de `integrations install claude-code`, para que convivan. |

### 7.1 Estado de SPEC-014 (contexto de tarea, 2026-12-16)

**Requisitos confirmados:** una sola llamada que reutiliza los motores y el selector de SPEC-013, de solo lectura (Requirement 1); determinismo, aislamiento por proyecto y ámbito, y fallos como advertencia o error explícito (Requirement 2). Se aplican las decisiones aceptadas D-10, D-33 y D-39 a D-43.

**Propuestas implementadas, pendientes de confirmación:** contrato de entrada y salida (Requirement 3), selección y presupuesto (Requirement 4) y CLI `sdlc-manager context` (Requirement 5), con D-44 a D-48.

**Decisiones pendientes:** D-17, D-18 y D-19 (implementadas con la opción recomendada) y D-44 a D-48. D-19 y D-44 se ajustarán tras validar en Kiro Crew y Codex (SPEC-015).

### 7.2 Estado de SPEC-015 (exportación nativa, 2026-12-16)

**Requisitos confirmados implementados:** exportación aditiva y reversible con plan previo, conflictos y backups (Requirement 1); dos destinos en Kiro con vinculación de ámbito y `REALM_MISMATCH`, y procedencia sin rutas absolutas (Requirement 2); los cuatro modos de inclusión de Kiro, el respaldo `--cli-fallback` y el recordatorio de `resources` (Requirement 3, salvo 3.4, que sigue como supuesto); clasificación contexto o activación, sin bloqueo y sin `VALIDADO EN CLIENTE REAL` (Requirement 4.1 a 4.3).

**Propuestas implementadas, pendientes de confirmación:** mapeo por cliente y CLI `export plan|apply|status|remove` (Requirement 5), con D-49 a D-54. Catálogo `builtin:catalog-e2e` y plantilla de informe para la validación (Requirement 6, tarea 4).

**Pendiente:** las sesiones reales (tareas 5 y 6: Kiro Crew en el trabajo, luego Codex; Claude Code cuando exista licencia), con la matriz a–j; D-07, D-20 (implementada la recomendación: no se toca `tech.md`), D-21 (las referencias `#[[file:...]]` hoy pasan tal cual a los tres clientes), D-22 (implementada: sin `PreToolUse`), D-23 y D-24.
