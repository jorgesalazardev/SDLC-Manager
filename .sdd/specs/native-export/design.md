# Diseño de la exportación nativa y la validación por cliente

## Overview

Un exportador por cliente transforma el catálogo del ámbito activo en un `ExportPlan` y lo aplica con primitivas seguras de escritura (plan, backup, escritura atómica, marcador, retiro) extraídas de `IntegrationInstaller` (1.045 líneas) a un módulo compartido; el instalador conserva su API. Después, una sesión real por cliente valida la exportación.

## Destinos de exportación en Kiro

Jorge mantiene sus steerings, hooks y skills en la carpeta global `~/.kiro`, no solo por workspace (confirmado el 2026-12-08). Por eso hay dos destinos:

| Destino | Ruta | Contenido |
|---|---|---|
| Global | `~/.kiro/steering/`, `~/.kiro/skills/`, `~/.kiro/hooks/` | Reglas de ámbito: en la máquina de trabajo, el catálogo de la **organización**; en la máquina personal, el catálogo **personal** |
| Workspace | `<repo>/.kiro/steering/`, `<repo>/.kiro/skills/`, `<repo>/.kiro/hooks/` | Lo específico del proyecto |

### Carga y precedencia (documentación oficial, revisada el 2026-12-08)

| Elemento | Global | Workspace | Precedencia |
|---|---|---|---|
| Steering | `~/.kiro/steering/` (IDE y CLI) | `.kiro/steering/` | Se fusionan; si hay instrucciones en conflicto, **gana el workspace** ([steering](https://kiro.dev/docs/steering/)) |
| Skills | `~/.kiro/skills/` (IDE y CLI) | `.kiro/skills/` | Se fusionan; con el mismo nombre **gana el workspace** ([skills](https://kiro.dev/docs/skills/)) |
| Hooks | `~/.kiro/hooks/` (CLI V3; también en IDE según [issue #5440](https://github.com/kirodotdev/Kiro/issues/5440)) | `.kiro/hooks/` | Se ejecutan ambos, global y workspace ([hooks](https://kiro.dev/docs/hooks/)); en `PreToolUse`, orden global → workspace con corte si uno bloquea (issue) |

Resumen de ámbitos: [configuration scopes](https://kiro.dev/docs/configuration/) ("Steering, Skills, Hooks: all scopes merged").

Consecuencias:
- Una regla de ámbito va al destino global; una regla de proyecto, al workspace, que puede concretarla o contradecirla porque gana.
- Los hooks globales se ejecutan junto a los del workspace: no se duplican comandos entre destinos.
- `KIRO_HOME` puede mover el directorio global (documentado para V3); el exportador lo respeta si está definido y lo reporta.
- En Kiro Crew, el código distingue la fuente de usuario `~/.kiro/steering` y la de workspace `<proyecto>/.kiro/steering` ([issue Crew #3551](https://github.com/kirodotdev/KiroCrew/issues/3551)); su precedencia propia no está verificada (`NOT_VERIFIED`), así que se asume la regla del IDE: gana el workspace.

### Ámbito y separación (D-03, D-08)

- El destino se vincula a un ámbito en su propio archivo administrado (`~/.kiro/.sdlc-manager-realm` o el equivalente en el repo). Si la instancia es de otro ámbito, `REALM_MISMATCH`.
- En la máquina de trabajo, el destino global solo recibe el catálogo de la organización. La instancia de trabajo no lee el catálogo personal.
- El exportador no escribe fuera del destino elegido ni sigue enlaces simbólicos que salgan de él.

## Kiro Crew: superficie IDE-like (D-06 aceptada)

Jorge usa en el trabajo una aplicación con ventana que llama Kiro Crew, parecida al Kiro IDE y orientada a RAG, MCPs y memoria persistente (D-06 aceptada: IDE-like, Kiro Crew). La exportación se diseña contra el comportamiento documentado del Kiro IDE, y los hallazgos específicos de Crew están en `docs/vision.md`, sección 5.1.

| Elemento | Diseño base (IDE-like) | Respaldo opcional (compatible con CLI V1/V2) |
|---|---|---|
| Steerings | Los cuatro modos: `always`, `fileMatch`, `manual`, `auto` (front matter en la primera línea; `auto` exige `name` y `description`) | Steerings críticos con `inclusion: always` |
| Skills | `SKILL.md` en `skills/` del destino | — |
| Hooks | Hook `SessionStart`/`PromptSubmit` que ejecuta `sdlc-manager context --format hook` | Mismo hook |
| Agentes personalizados | Fragmento `resources` con `file://~/.kiro/steering/**/*.md`, `file://.kiro/steering/**/*.md` y `skill://` equivalentes | Igual |

Particularidades de Crew a comprobar en la validación:
- Los eventos de archivo de los hooks (`FileCreated`, `FileEdited`, `FileDeleted`) no se disparan en Crew; no se diseñan activaciones sobre ellos.
- Los hooks de un proyecto solo se ejecutan si la persona los activa para esa carpeta; por eso las reglas de ámbito van al destino global.
- Los servidores MCP de proyecto no se cargan de forma automática ([issue Crew #3551](https://github.com/kirodotdev/KiroCrew/issues/3551)); SDLC-Manager se registra en el MCP global (`~/.kiro/settings/mcp.json`) o desde el panel de Crew.
- Los skills propios de Crew viven en `~/.kiro/crew/skills/`; el exportador no escribe ahí (carpeta administrada por Crew) y usa los destinos `skills/` de Kiro.

**Memoria y RAG de Crew [PROPUESTA]:** Crew tiene memoria persistente propia (preferencias, proyectos, historial, memoria semántica y episódica, lecciones) y una Knowledge Library para RAG ([memoria](https://kiro.dev/docs/crew/features/memory/), [knowledge](https://kiro.dev/docs/crew/features/knowledge/)). SDLC-Manager no duplica esa memoria conversacional ni escribe en `~/.kiro/crew/`; conserva memoria de ingeniería con estado y evidencia, separada por ámbito (ver `docs/vision.md`, sección 5.1).

## Mapeo por cliente

| Pieza | Kiro (global y workspace) | Codex | Claude Code |
|---|---|---|---|
| Perfil de stack | `steering/sdlc-stack-profile.md` (`always`), sin tocar `tech.md` | Bloque administrado en `AGENTS.md` | Bloque en `CLAUDE.md` (o `AGENTS.md`) |
| Steering `always` | `steering/<id>.md` | Bloque en `AGENTS.md` | Bloque en `CLAUDE.md` o `AGENTS.md` |
| Steering `fileMatch` | `steering/<id>.md` (mejora opcional) | `AGENTS.md` anidado o sección condicional (`PARTIAL`) | `.claude/rules/<id>.md` con `paths:` |
| Steering `auto` o `manual` | `steering/<id>.md` (mejora opcional) | Skill generado (`PARTIAL`) | Skill o `.claude/rules/` (`PARTIAL`) |
| Skill | `skills/<name>/` | `.agents/skills/<name>/` | `.claude/skills/<name>/` |
| Hooks | `hooks/sdlc-manager-*.json` | `.codex/hooks.json` | Hooks existentes |

Los detalles de formato (front matter en la primera línea, `version: "v1"`, límites de tamaño) están en `docs/vision.md`, sección 5. Las degradaciones de Codex y Claude Code no están verificadas con una sesión real.

## Arquitectura

```mermaid
flowchart LR
    CAT[Catalogo del ambito] --> PL[ExportPlanner por cliente y destino]
    PL --> PLAN[ExportPlan]
    PLAN --> W[Primitivas compartidas]
    W --> G[~/.kiro global]
    W --> P[<repo>/.kiro workspace]
    W --> C[Codex]
    W --> CC[Claude Code]
    IN[IntegrationInstaller] --> W
```

| Componente | Responsabilidad |
|---|---|
| `infrastructure/export/primitives.py` | Plan, backup, escritura atómica, marcador, retiro |
| `infrastructure/export/kiro.py` | Planificador de Kiro con destinos global y workspace |
| `infrastructure/export/codex.py`, `claude.py` | Planificadores de Codex y Claude Code |
| `cli.py` | `export plan|apply|status|remove` |

## Validación por cliente

Procedimiento: proyecto temporal ficticio y catálogo de ejemplo con **marcas únicas**; `export apply`; sesión real; el agente debe citar la marca; informe en `.sdd/audit/`; `export remove` y comprobar restauración.

| # | Comprobación |
|---|---|
| a | MCP conecta y lista herramientas |
| b | Recursos y prompts visibles donde el cliente los soporta |
| c | Steering `always` cargado |
| d | `fileMatch` incluido y no incluido |
| e | Hook entrega contexto visible |
| f | El agente llama a `get_task_context` |
| g | Skill exportado se activa |
| h | El ámbito no se mezcla |
| i | Retiro restaura |
| j | Destinos global y workspace se cargan y en conflicto gana el workspace |

El informe registra variante y versión de Kiro Crew, y sigue el formato de `.sdd/audit/`.

## Pruebas

- Plan y aplicación en directorios temporales, incluido un `HOME` temporal para el destino global.
- Conflicto, idempotencia, retiro selectivo; regresión del instalador.
- Front matter de Kiro como primera línea; límite de tamaño de Codex.
- Aislamiento: catálogo de la organización hacia un destino vinculado a `personal` falla, y viceversa.

## Riesgos

| Riesgo | Mitigación |
|---|---|
| Crew no aplica los modos `fileMatch`, `manual` y `auto` como el IDE (`NOT_VERIFIED`) | Respaldo opcional con `always`; comprobar en la validación (d). |
| Hooks de proyecto no se ejecutan en Kiro Crew | Base en steerings y destino global; validar en sesión real. |
| Codex omite hooks modificados hasta nueva confianza | El informe lo advierte. |
| Archivos exportados editados a mano | Marcador con huella; nunca sobrescribir sin conflicto explícito. |
| Extraer primitivas rompe el instalador | Pruebas existentes; sin cambio de comportamiento. |

## Correctness Properties

1. Exportar dos veces produce el mismo resultado.
2. Retirar deja intactos los archivos sin marcador.
3. Ningún archivo exportado contiene datos de otro ámbito.
4. Una degradación nunca se informa como soporte completo.
5. Ningún estado `VALIDADO EN CLIENTE REAL` sin sesión real y cita del agente.

### Garantías de escritura y validación de la exportación

El instalador existente conserva sus primitivas; esta versión no migra sus archivos ni
sus marcadores. El exportador conserva fuera del proyecto un recibo local por destino y
cliente, con la huella del manifiesto. Una discrepancia impide escribir o retirar; no se
adopta automáticamente un manifiesto anterior sin recibo. Los backups se verifican antes
del retiro. Una edición ajena observada al reaplicar impide restaurar el original completo.
Las operaciones de escritura se serializan por destino. Un fallo de E/S recuperable revierte
los archivos aplicados; una interrupción abrupta requiere inspección, no un reintento ciego.

El primer apply global de Kiro requiere confirmar el ámbito del home. Su vinculación
sobrevive al retiro. El hook verifica ámbito y catálogos antes de abrir la base de datos.
El plan previo del CLI va a stderr; stdout conserva un único documento JSON.
