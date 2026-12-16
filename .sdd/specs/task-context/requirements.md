# Requirements Document

## Introduction

Hoy un agente debe llamar a `get_sdlc_workflow`, `get_applicable_rules`, `get_applicable_practices` y `search_experiences` por separado y sin perfil de stack. Esta spec agrega la herramienta `get_task_context`, que compone en una sola respuesta determinista el perfil, los steerings, las reglas, las prácticas, las experiencias, los skills y los gates que aplican a una tarea, y su equivalente por CLI para los hooks. Es de solo lectura: no evalúa gates ni registra evidencias.

Estado (2026-12-16): implementada en la rama `feat/spec-014-task-context`. Los requisitos 1 y 2 están confirmados; los requisitos 3 a 5 se implementaron tal como se propusieron y siguen como propuesta hasta que Jorge los confirme. Las decisiones abiertas están en `docs/vision.md`, sección 7.

## Requisitos confirmados

### Requirement 1: Una sola llamada

**User Story:** Como agente, quiero una sola llamada con lo que aplica a mi tarea, para no recorrer varias herramientas.

#### Acceptance Criteria

1. WHEN se invoca `get_task_context` con proyecto, fase y archivos, THE Sdlc_Manager SHALL devolver el perfil, los steerings, las reglas, las prácticas, las experiencias, los skills y los gates aplicables.
2. THE Sdlc_Manager SHALL reutilizar los motores existentes y el selector de SPEC-013, sin duplicar condiciones.
3. THE Tool SHALL ser de solo lectura.

### Requirement 2: Determinismo y aislamiento

#### Acceptance Criteria

1. THE Sdlc_Manager SHALL devolver la misma respuesta para el mismo catálogo, SQLite y entrada.
2. THE Sdlc_Manager SHALL limitar los datos al proyecto y al ámbito de la instancia.
3. IF falla el catálogo o un motor, THEN THE Sdlc_Manager SHALL registrarlo como advertencia o error explícito y SHALL NOT presentarlo como "sin reglas".

### Restricciones heredadas (aceptadas)

- D-10: los errores son `{"error_code", "message", "retryable"}`.
- D-33: solo se usa contenido `approved`; un id no aprobado no se distingue de uno inexistente.
- D-39 a D-43: un catálogo y una base por ámbito; la vinculación se lee de `.sdlc-manager/config.json` del proyecto de la instancia, cuya raíz no puede fijar el `.env` del proyecto.
- No se revelan rutas del sistema de archivos ni se leen los archivos indicados en `files`.

## Propuestas (implementadas, pendientes de confirmación)

### Requirement 3: Contrato [PROPUESTA]

#### Acceptance Criteria

1. THE Input SHALL aceptar `project_id` (opcional si se resuelve desde `.sdlc-manager/config.json` del proyecto de la instancia, D-17), `phase` (obligatoria; etapa del workflow o evento de `SdlcEventType`, D-18), `files` (hasta 200 rutas relativas validadas), `event`, `task` (hasta 2.000 caracteres), `include_manual` y `max_chars` (por defecto 6.000, entre 500 y 20.000).
2. THE Output SHALL incluir `schema_version`, `project_id`, `phase`, `event`, `realm`, `profile`, `steerings`, `rules`, `practices`, `experiences`, `skills`, `gates`, `truncated`, `omitted` y `warnings`, con el origen de cada elemento (`origin`: `catalog_id`, `version`, `matched_by`).
3. IF `phase` o `event` no son válidos, `project_id` falta y no está en la configuración, o el proyecto no existe, THEN THE Tool SHALL responder `INVALID_ARGUMENT` o `PROJECT_NOT_FOUND` (D-10).

### Requirement 4: Selección y presupuesto [PROPUESTA]

#### Acceptance Criteria

1. THE Selector SHALL incluir steerings `always`, los `fileMatch` que coincidan, los `auto` cuyos términos coincidan con `phase` o `task` (D-44), y los `manual` o `auto` listados en `include_manual`; y aplicar `applies_to`.
2. THE Sdlc_Manager SHALL NOT invocar un modelo de lenguaje para elegir contenido.
3. WHEN la respuesta supere `max_chars`, THE Composer SHALL omitir elementos por prioridad inversa y listarlos en `omitted`. La prioridad es: reglas `BLOCK` y gates, perfil, steerings `always`, `fileMatch` (y pedidos), prácticas (y reglas que no bloquean), `auto`, experiencias, skills (D-46).
4. THE Formato_Hook SHALL usar 2.400 caracteres por defecto, por debajo del límite de 3.000 de Kiro CLI V3, y SHALL NOT superar su presupuesto.
5. THE Composer SHALL elegir skills aprobados pedidos por nombre o cuyos términos coincidan con la tarea (D-45), y hasta cinco experiencias aprobadas del componente inferido de los archivos (D-48).
6. THE Composer SHALL usar el perfil vinculado solo si la vinculación es del mismo ámbito y la configuración declara el mismo `project_id` (D-47).

### Requirement 5: CLI para hooks [PROPUESTA]

#### Acceptance Criteria

1. THE Cli SHALL ofrecer `sdlc-manager context --project-root . --phase <fase> [--file <ruta>]... [--event] [--task] [--include-manual <id>]... [--max-chars N] [--project-id] --format json|hook` con el mismo compositor y errores que la herramienta MCP.
2. THE Cli SHALL escribir los errores como JSON D-10 en stdout, con salida 40 si se rechaza, 51 si es reintentable y 50 si es inesperado. Los errores de sintaxis de argparse (salida 2, uso en stderr) siguen la convención del resto del CLI.

## Decisiones pendientes

- D-17, D-18 y D-19: implementadas con la opción recomendada; falta confirmarlas.
- D-44 a D-48: propuestas nuevas de esta spec.

Ver `docs/vision.md`, sección 7.

## Fuera De Alcance Inicial

- Evaluar gates o registrar evidencias desde esta herramienta.
- Selección semántica con LLM; almacenar el contexto generado.
- Prácticas personales o de organización en el contexto (necesitan actor u organización; ver D-08).
