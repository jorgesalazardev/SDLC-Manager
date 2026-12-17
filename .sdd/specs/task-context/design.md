# Diseño de `get_task_context`

## Overview

Un `TaskContextComposer` en la capa de aplicación (`application/services/task_context.py`) llama a servicios existentes y al selector de SPEC-013, ordena por prioridad, aplica el presupuesto y devuelve un modelo Pydantic. La herramienta MCP y el comando `context` son adaptadores delgados sobre el mismo compositor.

## Arquitectura

```mermaid
flowchart LR
    T[get_task_context MCP] --> C[TaskContextComposer]
    CLI[sdlc-manager context] --> C
    C --> CFG[ProjectConfigReader: project_id y perfil vinculado]
    C --> CAT[Catalog inmutable + steering_selector]
    C --> R[SdlcService: reglas, practicas, experiencias]
    C --> WF[WorkflowService: etapas y gates]
    C --> OUT[TaskContext JSON o render hook]
```

| Componente | Capa | Responsabilidad |
|---|---|---|
| `application/task_context_schemas.py` | Aplicación | `TaskContextInput` (estricto, `extra=forbid`, rutas con `check_relative_paths`, compartido con `SdlcEvent`) y `TaskContext` con sus elementos inmutables. |
| `application/services/task_context.py` | Aplicación | Compositor: resolución de proyecto, fase y evento; piezas; prioridad y presupuesto; `warnings`. |
| `application/services/task_context_hook.py` | Aplicación | Render Markdown con tope duro de caracteres. |
| `domain/ports/context_readers.py` (`ProjectConfigReader`) | Dominio | Puerto de lectura de `.sdlc-manager/config.json`. |
| `infrastructure/catalog/binding.py` (`ProjectBinding`, `bound_project_id`) | Infraestructura | Adaptador sobre la raíz del proyecto de la instancia; rechaza enlaces simbólicos. |
| `engines/term_matcher.py` | Engines | Términos normalizados (minúsculas, sin acentos, sin palabras vacías, 3 o más caracteres). |
| `engines/steering_selector.py` | Engines | `SelectionContext.terms`: un `auto` también se incluye si coincide por términos. Sin términos, el comportamiento de SPEC-013 no cambia. |
| `domain/catalog.py` | Dominio | `Catalog.origins` y `Catalog.origin(piece, id)`: el `catalog_id` de cada elemento, de solo lectura. |
| `mcp/server.py`, `cli.py` | Adaptadores | Herramienta `get_task_context` (22 herramientas) y comando `context`. |

## Contrato

```text
TaskContextInput: project_id?, phase, files[<=200], event?, task?(<=2000), include_manual[<=50], max_chars=6000 (500..20000)
TaskContext: schema_version="1.0", project_id, phase, event?, realm{kind, organization_id?}?,
  profile?, steerings[{id, title, inclusion, body}], rules[{id, name, severity, action, target_gate, description}],
  practices[{id, title, intervention_message, severity}], experiences[{id, title, lesson_learned, solution, component}],
  skills[{id, description, prompt}], gates[{code, required, checks}],
  truncated, omitted[{piece, id}], warnings[{code, piece, message}]
Cada elemento: origin{catalog_id?, version?, matched_by}
```

`gates` lista los gates habilitados de la etapa; no los evalúa. Para decidir se usan `evaluate_gate` o `process_sdlc_event`.

## Resolución

1. Proyecto (D-17): `project_id` o, si falta, el de `.sdlc-manager/config.json` del proyecto de la instancia. Sin valor o no UUID: `INVALID_ARGUMENT`. El MCP no acepta una raíz de proyecto: usa la de la instancia (D-43).
2. Workflow del proyecto: `PROJECT_NOT_FOUND` y `WORKFLOW_NOT_FOUND` son errores, no advertencias.
3. Fase (D-18): código de etapa del workflow o valor de `SdlcEventType`; otra: `INVALID_ARGUMENT` con la lista válida.
4. Evento: `event` normalizado con `normalize_event_name` (SPEC-012) y validado; si falta, la fase si es un evento, `file_changed` si hay archivos, o ninguno. La etapa para reglas y prácticas es la fase, como en el procesador de eventos.
5. Componente: `infer_component(files)`, el mismo de `context_resolver`.

## Selección

1. Reglas: `SdlcService.get_applicable_rules` con `{event, stage, changed_files, component, project_id}`. Paridad probada con la herramienta.
2. Prácticas: `SdlcService.get_applicable_practices` con el mismo contexto y sin `actor_id` ni `organization_id`: solo prácticas globales y del proyecto.
3. Perfil: `bound_profile` (mismo ámbito, aprobado) y solo si la configuración declara un `project_id` UUID igual al pedido (D-47).
4. Steerings: `select` de SPEC-013 con `terms = terms_of(phase, task)`. `matched_by`: `always`, `fileMatch`, `requested` o `auto_terms` (D-44).
5. Skills: aprobados, pedidos por nombre o con términos comunes entre la tarea (no la fase) y `name` o `description` (D-45). `prompt` es el cuerpo del skill, sin interpolar; `version` sale de `metadata.version`.
6. Experiencias: `search_experiences(component, project_id)` aprobadas, las cinco más recientes; el id desempata (D-48). Sin componente no hay experiencias.
7. Nombres de `include_manual` sin un steering o skill aprobado: advertencia `CATALOG_NOT_FOUND`, sin distinguir borrador de inexistente (D-33).

## Prioridad y presupuesto

| Prioridad | Piezas |
|---|---|
| 1 (nunca se omite) | Reglas `BLOCK` y gates |
| 2 | Perfil |
| 3 | Steerings `always` |
| 4 | Steerings `fileMatch` y pedidos en `include_manual` |
| 5 | Reglas que no bloquean y prácticas |
| 6 | Steerings `auto` por términos |
| 7 | Experiencias |
| 8 | Skills |

Dentro de una prioridad el orden es por pieza e id. `max_chars` mide el JSON compacto de la respuesta (`json_size`). Mientras se supere, se omite el último elemento (prioridad inversa) y se agrega a `omitted`. Si solo quedan elementos de prioridad 1 y aún se supera, se agrega `BUDGET_EXCEEDED` y `truncated` es `true` (D-46).

| Superficie | Presupuesto | Fuente |
|---|---|---|
| Herramienta MCP | 6.000 caracteres | Valor propio |
| Hook | 2.400 caracteres | Kiro CLI V3 guarda en archivo la salida mayor a 3.000; Codex usa 2.500 tokens por defecto |

El render `hook` aplica el mismo omitido, ordena reglas y gates primero y además un tope duro: reserva la línea final de advertencias (códigos con conteo) y omitidos (número), y corta el cuerpo con `[contexto recortado por presupuesto]` si no cabe. Así nunca supera su presupuesto y no pierde las advertencias. Los skills van solo con nombre y descripción.

## Advertencias

| Código | Pieza | Cuándo |
|---|---|---|
| `CATALOG_NOT_CONFIGURED` | `catalog` | La instancia no tiene catálogo. |
| `CATALOG_NOT_FOUND` | `catalog` | Un nombre de `include_manual` no es un steering ni un skill aprobado. |
| `PROFILE_NOT_BOUND` | `profile` | Sin vinculación aprobada en este ámbito. |
| `PROFILE_PROJECT_MISMATCH` | `profile` | La vinculación es de otro proyecto. |
| `PROFILE_PROJECT_UNVERIFIED` | `profile` | La configuración tiene vinculación pero no declara `project_id`: no se puede comprobar el proyecto. |
| Código del `SdlcError` (p. ej. `POLICY_EVALUATION_ERROR`, `INVALID_ARGUMENT`) | Pieza que falló | Un motor o la configuración fallan; el resto se compone. |
| `INTERNAL_ERROR` | Pieza que falló | Excepción inesperada; la traza va a stderr y el mensaje no revela rutas. |
| `BUDGET_EXCEEDED` | `rule` | Las piezas de prioridad 1 superan `max_chars`. |

## CLI

`sdlc-manager context` valida la entrada con el mismo modelo, arma el contenedor con la raíz de `--project-root` (D-40 y D-43) y llama al mismo compositor. `--format json` (6.000 por defecto) escribe el mismo objeto que la herramienta; `--format hook` (2.400 por defecto) escribe el render. Errores: JSON D-10 en stdout; salida 40 si se rechaza (argumentos, proyecto o almacenamiento), 51 si es reintentable y 50 si es inesperado. Los errores de sintaxis de argparse siguen la convención del resto del CLI (uso en stderr, salida 2). Como el CLI de eventos, el arranque comprueba la marca de ámbito y aplica migraciones si `auto_migrate`; la composición no escribe.

## Componentes y seguridad

- El compositor no depende de SDKs de clientes ni de la infraestructura: recibe `SdlcService`, `WorkflowService`, `Catalog` y un `ProjectConfigReader`.
- `files` se valida como `affected_files` (relativas, sin `..`) y solo se usa para patrones; no se leen archivos del disco. `task` se limita en longitud. El contenido del catálogo es texto.
- `get_applicable_rules` agrega `version` a cada regla para el origen (campo nuevo, compatible).

## Pruebas

`tests/integration/test_task_context.py` (compositor con SQLite real y catálogo ficticio): todas las piezas; pedidos y nombres desconocidos sin revelar borradores; skills por términos; paridad con reglas y prácticas; aislamiento entre proyectos y ámbitos; experiencias limitadas; presupuesto y `omitted`; `BUDGET_EXCEEDED`; determinismo y base sin cambios (hash del archivo); `project_id` desde la configuración; fallos de motor como advertencias; resolución de fase y evento; sin rutas. `tests/integration/test_task_context_mcp.py`: herramienta por MCP en memoria y CLI en proceso (json, hook, errores 40/50/51). `tests/unit/test_task_context_parts.py`: términos, selector, validación de entrada, render y gates deshabilitados. Todas en proceso para que cuenten en la cobertura.

## Riesgos

| Riesgo | Mitigación |
|---|---|
| El agente no llama a la herramienta | Archivos exportados y hooks (SPEC-015). |
| Respuesta demasiado grande | Presupuesto, prioridad, `omitted`. |
| Coincidencia `auto` pobre o ruidosa | Palabras vacías y mínimo de 3 caracteres; descripciones precisas; ajustar tras la validación (D-44). |
| Filtro de términos en español e inglés incompleto | Lista corta y explícita en `term_matcher`; ampliar con casos reales. |

## Correctness Properties

1. La respuesta es una función pura del catálogo, SQLite y entrada.
2. Ningún elemento de otro proyecto o ámbito aparece.
3. Un fallo de un motor aparece en `warnings`.
4. La herramienta nunca escribe en SQLite.
5. La salida hook nunca supera su presupuesto.
