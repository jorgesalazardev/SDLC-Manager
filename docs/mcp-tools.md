# Herramientas MCP

Todas las herramientas usan entradas Pydantic y devuelven objetos estructurados. El transporte del MVP es `stdio`.

| Herramienta | Propósito |
| --- | --- |
| `health_check` | Comprueba base local, transporte y cantidad de políticas. |
| `list_policies` | Lista reglas con filtros `status` y `severity`. |
| `get_applicable_rules` | Busca reglas para evento, etapa, archivos y componente. |
| `evaluate_gate` | Evalúa y persiste un gate para una HU. |
| `register_experience` | Crea una experiencia en `PENDING`. |
| `search_experiences` | Busca experiencias aprobadas o, si se solicita, pendientes. |
| `review_experience` | Aprueba o rechaza memoria técnica. |
| `register_evidence` | Registra evidencia en `PENDING`. |
| `verify_evidence` | Registra aprobación humana o rechazo. |
| `analyze_user_story` | Detecta descripción, criterios, dependencias y reglas aplicables. |
| `start_sprint` | Analiza todas las historias de un proyecto o sprint. |
| `create_project` | Prepara un proyecto local para el análisis. |
| `create_sprint` | Crea un sprint local. |
| `create_user_story` | Crea una historia local. |
| `get_sdlc_workflow` | Consulta el workflow asignado a un proyecto. |
| `customize_sdlc_workflow` | Crea una versión derivada del workflow de un proyecto. |
| `register_practice` | Registra una práctica en estado pendiente. |
| `review_practice` | Aprueba o rechaza una práctica. |
| `list_practices` | Lista prácticas aprobadas o pendientes. |
| `get_applicable_practices` | Obtiene recomendaciones aprobadas para un contexto. |
| `process_sdlc_event` | Procesa un evento normalizado con idempotencia local y devuelve una decisión estructurada. |

## Recursos y prompts del catálogo (SPEC-013)

Superficie secundaria y de solo lectura (ADR 0013). Solo se sirve contenido aprobado del ámbito activo; nunca se revelan rutas del sistema de archivos. El catálogo se configura con `SDLC_MANAGER_CATALOG_PATHS` (lista JSON de raíces de un mismo ámbito: rutas absolutas, `builtin:<nombre>` o `project:<ruta>`, D-40); sin valor, el índice está vacío. Solo los skills con `metadata.status: approved` aparecen en el índice y como prompts; sin estado, `draft` o `rejected` no se publican (D-33).

| URI o nombre | Tipo | Contenido |
| --- | --- | --- |
| `sdlc://catalog` | Recurso | Índice JSON: ámbito, catálogos, perfiles, steerings y skills aprobados. |
| `sdlc://profiles/{id}` | Plantilla y recurso concreto por perfil | Perfil de stack en JSON. |
| `sdlc://steerings/{id}` | Plantilla y recurso concreto por steering | Steering en JSON, con `inclusion`, `fileMatchPattern`, `applies_to` y `body`. |
| Prompt `<name>` | Prompt por skill aprobado | Cuerpo del skill; los argumentos opcionales `task` y `files` se agregan como secciones al final, sin interpolación. |

Un recurso o prompt inexistente, en borrador o de otro ámbito responde un error de protocolo `-32602` cuyo mensaje es el JSON estándar:

```json
{"error_code": "CATALOG_NOT_FOUND", "message": "Perfil no encontrado en el catalogo activo: x", "retryable": false}
```

CLI: `sdlc-manager catalog validate [--catalog-path <raíz>]` informa errores por archivo (código, raíz, ruta relativa y campo; p. ej. `DUPLICATE_KEY` o `INVALID_PATTERN`) con salida 40, y en la salida correcta `skills_without_status`; `sdlc-manager catalog bind --project-root . --profile <id>` guarda la vinculación en `.sdlc-manager/config.json`.

Al arrancar (servidor y `sdlc-manager event process`), si la base pertenece a otro ámbito se rechaza antes de migrar o escribir con:

```json
{"error_code": "STORAGE_REALM_MISMATCH", "message": "La base de datos pertenece al ambito personal y esta ejecucion es del ambito organization/acme; no se reasigna. ...", "retryable": false}
```

El servidor lo escribe en stderr y termina con salida 1; el CLI de eventos lo devuelve como resultado `ERROR` con salida 50 (D-39).

## Contexto de tarea (SPEC-014)

`get_task_context` compone lo que aplica a una tarea en una respuesta determinista. Es de solo lectura: no evalúa gates ni registra evidencias (para eso están `evaluate_gate` y `process_sdlc_event`), no escribe en SQLite, no lee los archivos indicados y no invoca modelos de lenguaje.

Entrada (`input`):

| Campo | Regla |
| --- | --- |
| `project_id` | Opcional (D-17): sin valor se toma el `project_id` de `.sdlc-manager/config.json` del proyecto de la instancia (`SDLC_MANAGER_PROJECT_ROOT` o directorio de arranque, D-43). |
| `phase` | Obligatoria: una etapa del workflow del proyecto o un evento de `SdlcEventType` (D-18). Otra: `INVALID_ARGUMENT` con la lista válida. |
| `files` | Hasta 200 rutas relativas (sin `/` inicial ni `..`); solo se comparan con patrones. |
| `event` | Opcional; se normaliza (`file_change` → `file_changed`). Sin valor: la fase si es un evento, `file_changed` si hay archivos, o ninguno. |
| `task` | Opcional, hasta 2.000 caracteres; sus palabras eligen steerings `auto` y skills. |
| `include_manual` | Ids de steerings (`manual` o `auto`) o nombres de skills pedidos explícitamente. |
| `max_chars` | 6.000 por defecto, entre 500 y 20.000. |

Salida: `schema_version`, `project_id`, `phase`, `event`, `realm`, `profile`, `steerings`, `rules`, `practices`, `experiences`, `skills`, `gates`, `truncated`, `omitted` y `warnings`. Cada elemento trae `origin` con `catalog_id`, `version` y `matched_by` (`binding`, `always`, `fileMatch`, `requested`, `auto_terms`, `policy`, `practice`, `component` o `stage`).

- Solo contenido `approved` del ámbito activo (D-33). Un id pedido que no existe o no está aprobado da la advertencia `CATALOG_NOT_FOUND`, sin distinguir un borrador de un id inexistente.
- El perfil sale de la vinculación de `.sdlc-manager/config.json` y solo si es del mismo ámbito y la configuración declara el mismo `project_id`; si no, `PROFILE_NOT_BOUND`, `PROFILE_PROJECT_MISMATCH`, `PROFILE_PROJECT_UNVERIFIED` (sin `project_id` en la configuración) o `INVALID_ARGUMENT`.
- Reglas y prácticas reutilizan `get_applicable_rules` y `get_applicable_practices` (sin actor ni organización: solo prácticas globales y del proyecto). Las experiencias, hasta 5 aprobadas del componente inferido de los archivos. Los gates son los de la etapa, sin evaluar.
- Presupuesto: `max_chars` mide el JSON compacto. Si se supera, se omite por prioridad inversa y cada omisión se lista en `omitted`: skills, experiencias, steerings `auto`, prácticas y reglas que no bloquean, steerings `fileMatch` y pedidos, steerings `always`, perfil. Las reglas `BLOCK` y los gates nunca se omiten; si solos superan el presupuesto, se agrega `BUDGET_EXCEEDED`.
- Un fallo de una pieza no se presenta como "sin reglas": queda en `warnings` (`{code, piece, message}`, p. ej. `POLICY_EVALUATION_ERROR` o `INTERNAL_ERROR`) y el resto se compone. Sin catálogo: `CATALOG_NOT_CONFIGURED`.
- Errores (D-10): `INVALID_ARGUMENT`, `PROJECT_NOT_FOUND` y `WORKFLOW_NOT_FOUND`.

CLI para hooks, con el mismo compositor y los mismos errores:

```bash
sdlc-manager context --project-root . --phase development --file src/app.py [--task "..."] [--include-manual <id>]... [--max-chars N] --format json|hook
```

`json` escribe el mismo objeto que la herramienta (presupuesto 6.000). `hook` escribe Markdown breve, con reglas y gates primero, que nunca supera el presupuesto (2.400 por defecto, por debajo del límite de 3.000 de Kiro CLI V3, D-19). Los skills aparecen solo con nombre y descripción (el `prompt` va en `json`). Si el texto no cabe, el cuerpo se corta con `[contexto recortado por presupuesto]`, pero antes se reserva la línea final con los códigos de advertencia y el número de omitidos, para que no se pierdan. Salida 0 si compone; un error se escribe como JSON D-10 en stdout con salida 40 (argumentos, proyecto o almacenamiento rechazados), 51 si es reintentable y 50 si es inesperado. Como en el resto del CLI, un error de sintaxis de argparse (falta `--phase`, `--max-chars` no entero o `--format` inválido) escribe el uso en stderr y sale con 2.

`get_applicable_rules` incluye ahora la `version` de cada regla (campo nuevo, compatible).

## Workflow

`get_sdlc_workflow` recibe `project_id` y devuelve la versión, etapas, gates, verificaciones y excepciones del proyecto.

`customize_sdlc_workflow` recibe `project_id`, `name`, `version`, etapas y excepciones opcionales. La operación crea una copia derivada; no modifica la plantilla de origen. Las excepciones nuevas quedan `PENDING` hasta contar con una aprobación registrada.

## Memoria y prácticas

`register_experience` acepta opcionalmente `memory_type`, `technology`, `category`, `scope`, `author` y `related_experience_ids`. La experiencia queda `PENDING`.

`register_practice` acepta `context`, `triggers`, `intervention_message`, `severity`, `scope` y una experiencia de origen opcional. La práctica queda `PENDING` y no puede producir `BLOCK`. Solo una práctica aprobada aparece en `get_applicable_practices`.

Las prácticas `PROJECT`, `PERSONAL` y `ORGANIZATION` requieren respectivamente `project_id`, `owner_id` u `organization_id`. `get_applicable_practices` recibe el contexto de esos identificadores para mantener el aislamiento.

## Ejemplo de evaluación

Entrada conceptual:

```json
{
  "project_id": "uuid-del-proyecto",
  "user_story_id": "uuid-de-la-historia",
  "gate": "task_completion",
  "context": {
    "event": "file_changed",
    "changed_files": ["artifacts/sample.artifact"]
  }
}
```

Respuesta cuando faltan evidencias:

```json
{
  "result": "BLOCK",
  "gate": "task_completion",
  "triggered_rules": ["DEMO-001"],
  "missing_evidence": ["baseline_reference", "comparison_result", "closure_evidence"],
  "pending_evidence": [],
  "rejected_evidence": [],
  "not_applicable_checks": [],
  "workflow_findings": [{"check": "closure_evidence", "status": "MISSING"}],
  "evaluation_errors": [],
  "deduplicated_policy_rules": [],
  "explanation": "Faltan evidencias obligatorias para reglas aprobadas"
}
```

`evaluate_gate` combina el resultado del workflow y de las políticas con precedencia `BLOCK > WARN > PASS`. Los checks compartidos se declaran con `workflow_checks` en la política para evitar evaluar dos veces la misma condición. Una excepción solo puede omitir controles cuando está vigente, tiene referencia y responsable, y una autoridad confiable la autoriza; la implementación predeterminada no autoriza excepciones.

## process_sdlc_event

Recibe un objeto de evento con `event_id`, `event_type`, `source_client`, alcance, `timestamp`, archivos afectados, contexto y `schema_version`. Los UUID serializados como texto JSON se convierten internamente a `uuid.UUID` y conservan `format: uuid` en JSON Schema.

Los eventos sin evaluación de gate devuelven `decision: null`; esto no representa `PASS`. Los reintentos del mismo evento devuelven `status: DUPLICATE` y no repiten evaluaciones ni auditorías. Si el mismo `event_id` contiene otro payload, devuelve `EVENT_ID_REUSED`.

## Nombres de evento

El nombre canónico del evento de archivo es `file_changed`. `file_change` se acepta como alias obsoleto en las herramientas MCP (incluidos `get_applicable_rules`, `get_applicable_practices` y `process_sdlc_event`), en el CLI `event process --stdin`, en las reglas YAML y en las prácticas, y registra una advertencia en `stderr`. Ambos nombres devuelven las mismas reglas y prácticas.

## Errores

Los errores de validación de entrada son rechazados por el esquema MCP. Los errores de dominio incluyen proyecto o historia inexistente, política inválida y referencia de evidencia no permitida. No se aceptan rutas locales absolutas ni segmentos `..`.

Los errores de dominio y los inesperados se devuelven con `isError: true`. El texto y `structuredContent` llevan el mismo objeto JSON; no incluyen trazas, rutas internas ni valores rechazados:

```json
{"error_code": "PROJECT_NOT_FOUND", "message": "Proyecto no encontrado", "retryable": false}
```

| `error_code` | Cuándo |
| --- | --- |
| `PROJECT_NOT_FOUND` | El proyecto no existe. |
| `STORY_NOT_FOUND` | La historia no existe en el proyecto. |
| `WORKFLOW_NOT_FOUND` | El proyecto no tiene workflow o este no existe. |
| `INVALID_ARGUMENT` | Argumento de dominio inválido (por ejemplo, gate no configurado o referencia de evidencia no permitida). |
| `POLICY_LOAD_ERROR` | Una política YAML no cumple el contrato. |
| `POLICY_EVALUATION_ERROR` | Una condición de una política usa un operador no permitido o no cumple el contrato cerrado. |
| `CATALOG_INVALID` | El catálogo no cumple el contrato (arranque y CLI `catalog`). |
| `CATALOG_REALM_MIXED` | Las raíces del catálogo declaran ámbitos distintos, o se intenta re-vincular un proyecto a otro ámbito. |
| `CATALOG_NOT_FOUND` | Perfil, steering o prompt inexistente, en borrador o de otro ámbito. |
| `CATALOG_IO_ERROR` | Solo CLI `catalog`: error del sistema de archivos al vincular; sin rutas ni traza. |
| `REALM_MISMATCH` | Solo CLI `export`: el destino o el proyecto están vinculados a otro ámbito (SPEC-015). |
| `EXPORT_CONFLICT` | Solo CLI `export`: archivo ajeno, editado a mano, con marcadores rotos o por encima del límite; no se escribe nada. |
| `UNSAFE_PATH` | Solo CLI `export`: la ruta saldría del destino o atraviesa un enlace simbólico. |
| `INTERNAL_ERROR` | Error inesperado; la traza solo se registra en `stderr`. |

El esquema publicado de `process_sdlc_event` enumera solo los nombres canónicos; el alias `file_change` se acepta al validar la entrada aunque no aparezca en ese enum.

Pendiente: el procesador de eventos y el CLI siguen devolviendo `APPLICATION_ERROR` para los errores de caso de uso. Alinearlos con estos códigos es la tarea 2.3 de SPEC-012 y requiere una decisión; queda diferido.
