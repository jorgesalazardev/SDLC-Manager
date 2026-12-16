# Requirements Document

## Introduction

Esta épica redefine la dirección de SDLC Manager: de un servidor MCP de gobernanza a un compañero de ingeniería que sea la única fuente de verdad del SDLC y recuerde preferencias de stack, steerings, skills, hooks y gates. El propósito, los hechos verificados, los casos de uso y el registro de decisiones están en [`docs/vision.md`](../../../docs/vision.md).

La épica no implementa funcionalidad. Fija el modelo, el orden de entrega y los límites de sus specs hijas:

| Spec | Nombre | Contenido |
|---|---|---|
| SPEC-012 | `mcp-foundation-fixes` | Prerrequisitos: evento canónico, errores estructurados, transporte `stdio` |
| SPEC-016 | `core-robustness` | Robustez del núcleo: errores visibles en el procesador, transacción por caso de uso, transporte `stdio` oficial |
| SPEC-017 | `uvx-distribution` | Distribución con `uvx` sin clonar, datos en el directorio del usuario e instalador portable (añadida el 2026-12-14) |
| SPEC-013 | `catalog-profile-steerings-skills` | Catálogo por ámbito: perfil, steerings, skills; recursos y prompts MCP |
| SPEC-014 | `task-context` | Herramienta `get_task_context` y CLI `context` |
| SPEC-015 | `native-export` | Exportación nativa por cliente y validación de punta a punta |

## Glosario

Perfil de stack, steering, skill, hook, gate, catálogo, ámbito, exportación nativa y fuente de verdad se definen en `docs/vision.md` y en SPEC-013. El estado de capacidad (`IMPLEMENTADO`, `PROBADO CON MOCK`, `VALIDADO EN CLIENTE REAL`, `PARTIAL`, `NOT_VERIFIED`, `UNSUPPORTED`) es el de SPEC-010.

## Requisitos confirmados

### Requirement 1: Objetivo único

**User Story:** Como desarrollador, quiero una fuente de verdad que conduzca mi SDLC y recuerde mis preferencias, para no repetirlas en cada sesión ni en cada cliente.

#### Acceptance Criteria

1. THE Sdlc_Manager SHALL conservar y consultar perfiles de stack, steerings, skills, reglas y gates desde una única fuente de verdad.
2. WHEN un cliente consulta una tarea, THE Sdlc_Manager SHALL entregar el contexto aplicable sin que el usuario reescriba sus preferencias.
3. THE Sdlc_Manager SHALL seguir funcionando de forma local mediante `stdio`, CLI y archivos exportados, sin servicios externos.

### Requirement 2: Decisiones tomadas (Jorge, 2026-12-08)

#### Acceptance Criteria

1. THE Sdlc_Manager SHALL usar `file_changed` como nombre canónico del evento de archivo y aceptar `file_change` como alias obsoleto (D-01, SPEC-012).
2. THE Sdlc_Manager SHALL mantener `stdio` como único transporte; HTTP y autenticación quedan fuera de alcance (D-02).
3. THE Sdlc_Manager SHALL mantener un catálogo central por ámbito (organización o personal) y exportarlo a cada repositorio (D-03, SPEC-013 y SPEC-015).
4. THE Work_Instance SHALL NOT heredar preferencias personales (D-08, ADR 0015).
5. THE Kiro_Export SHALL diseñarse para una superficie IDE-like, la de Kiro Crew en el trabajo, con los modos de inclusión `fileMatch`, `manual` y `auto`, y ofrecer como opción el respaldo compatible con el CLI (D-06 aceptada: IDE-like, Kiro Crew; SPEC-015).
6. THE Kiro_Export SHALL soportar los destinos global `~/.kiro/` (reglas de ámbito) y workspace `<repo>/.kiro/` (específico del proyecto); en la máquina de trabajo, el destino global solo recibe el catálogo de la organización (D-03, D-08; SPEC-015).

### Requirement 3: Orden de clientes

#### Acceptance Criteria

1. THE Sdlc_Manager SHALL validar de punta a punta primero con Kiro en el trabajo, después con Codex en proyectos personales y después con Claude Code (ADR 0017).
2. WHEN OpenCode esté en pausa, THE Sdlc_Manager SHALL conservar su código y pruebas sin ampliarlos ni retirarlos (ADR 0016).
3. THE Validation_Report SHALL marcar `VALIDADO EN CLIENTE REAL` solo después de una sesión real en la que el agente confirme la recepción del contexto.

### Requirement 4: Separación de ámbitos

#### Acceptance Criteria

1. THE Catalog_Loader SHALL tratar los ámbitos `organization` y `personal` como aislados.
2. IF una configuración mezcla ámbitos en una misma instancia, THEN THE Sdlc_Manager SHALL rechazar el arranque.
3. THE Repository SHALL NOT contener contenido, código o información interna de una organización.

### Requirement 5: Prerrequisitos técnicos y alcance contenido

#### Acceptance Criteria

1. WHEN SPEC-012 no esté completada, THE Delivery_Plan SHALL NOT iniciar SPEC-014 ni SPEC-015.
2. THE Sdlc_Manager SHALL conservar SQLite y `stdio` local, sin telemetría ni servicios remotos.
3. THE Sdlc_Manager SHALL reutilizar los motores Policy, Practice, Evidence, Workflow y Experience, `SdlcEventProcessor` e `IntegrationInstaller`.

## Propuestas

### Requirement 6: Modelo de cinco piezas y superficies MCP [PROPUESTA]

#### Acceptance Criteria

1. THE Sdlc_Manager SHALL organizar su conocimiento en perfil de stack, steerings, skills, hooks y gates, mapeando los motores existentes sin cambiar su contrato.
2. THE Sdlc_Manager SHALL exponer perfil y steerings como recursos MCP, skills como prompts MCP y acciones como herramientas.
3. THE Sdlc_Manager SHALL ofrecer `get_task_context` como herramienta y SHALL NOT depender de prompts MCP como único canal de un skill.

Detalle y razones: ADR 0013.

### Requirement 7: Fuente de verdad y exportación nativa [PROPUESTA]

#### Acceptance Criteria

1. THE Exporter SHALL generar los archivos nativos de cada cliente desde el catálogo, de forma aditiva y reversible.
2. THE Sdlc_Manager SHALL aplicar bloqueos únicamente mediante hooks y gates.

Detalle: ADR 0014 y SPEC-015.

## Decisiones pendientes

El registro completo está en `docs/vision.md`, sección 7. Siguen abiertas, entre otras: D-04 (licencia), D-07 (cierre de SPEC-010) y D-09 (transporte propio, se ejecuta en SPEC-016). D-05 (Dependabot) quedó resuelta el 2026-12-10. D-10 (formato del error MCP) quedó aceptada el 2026-12-10.

## Alcance MVP de la épica

SPEC-012, SPEC-016, SPEC-013, SPEC-014 y SPEC-015 para Kiro; después Codex.
