# Diseño de la dirección Companion

## Overview

SDLC Manager conserva su núcleo (motores deterministas, SQLite, procesador de eventos) y agrega una capa de **catálogo** (perfil, steerings, skills), la herramienta `get_task_context` y una **exportación nativa** por cliente. El MCP es la fuente de verdad que sirve contexto bajo demanda y genera los archivos que cada cliente carga por sí mismo. Los hechos que motivan el diseño están en `docs/vision.md`, secciones 2 y 5.

## Arquitectura

```mermaid
flowchart LR
    subgraph Catalogo[Catalogo central por ambito]
        P[Perfil de stack]
        S[Steerings]
        K[Skills]
    end
    Catalogo --> L[Catalog_Loader]
    L --> TC[get_task_context]
    L --> R[Recursos MCP]
    L --> PR[Prompts MCP]
    L --> X[Exportador nativo]
    PE[Motores existentes] --> TC
    E[SdlcEventProcessor] --> TC
    TC --> M[MCP stdio]
    R --> M
    PR --> M
    X --> A1[.kiro/...]
    X --> A2[AGENTS.md, .agents/skills, .codex/hooks.json]
    X --> A3[CLAUDE.md, .claude/...]
    H[Hooks del cliente] -->|CLI context| TC
```

## Mapeo de las cinco piezas

| Pieza | Estado actual | Dónde se resuelve |
|---|---|---|
| Perfil de stack | Inexistente (`MemoryType.PREFERENCE` y `technology` son texto libre) | SPEC-013 |
| Steerings | Parcial: prácticas aprobadas y reglas de gobernanza | SPEC-013 |
| Skills | Solo `.sdd/skills/`, sin front matter estándar | SPEC-013 |
| Hooks | Adaptadores por cliente y procesador de eventos | SPEC-015 |
| Gates | `PolicyEngine`, gates del workflow, evidencias | SPEC-014 (lista), SPEC-015 (enforcement real) |

## Entrega por olas

```mermaid
flowchart LR
    W0[SPEC-012 Prerrequisitos] --> W0b[SPEC-016 Robustez del nucleo]
    W0b --> W1[SPEC-013 Catalogo]
    W1 --> W2[SPEC-014 get_task_context]
    W2 --> W3[SPEC-015 Exportacion y validacion Kiro]
    W3 --> W4[SPEC-015 Codex]
```

La rebanada de Kiro debe estar en uso diario antes de invertir en Codex.

## Decisiones técnicas

1. Catálogo de archivos versionables en Git; SQLite conserva eventos, evidencias, memoria y prácticas.
2. Vocabulario de inclusión de Kiro (`always`, `fileMatch`, `manual`, `auto`) como formato fuente de steerings.
3. Contexto, no control: solo hooks y gates pueden detener una acción.
4. Una instancia, un ámbito (ADR 0015).
5. Sin LLM en la selección de contenido.

Los componentes y sus rutas se detallan en cada spec hija.

## Riesgos

| Riesgo | Mitigación |
|---|---|
| El agente no recibe la salida del hook (observado como `PARTIAL` en Kiro) | SPEC-015 exige que el agente cite el contexto; si no, `NOT_VERIFIED`. |
| Comportamiento de Crew distinto del Kiro IDE en modos de inclusión u hooks de proyecto | Diseño contra el IDE; comprobaciones d y j de SPEC-015 en sesión real. |
| Fuga entre ámbitos | ADR 0015, comprobación en el exportador y prueba de no mezcla. |
| Sobreingeniería del catálogo | Esquemas mínimos, sin herencia en el MVP. |

## Correctness Properties

1. Aislamiento de ámbito en respuestas, recursos, prompts y exportaciones.
2. Determinismo de `TaskContext` para el mismo catálogo, proyecto, fase y archivos.
3. Un error de catálogo o de motor nunca se presenta como ausencia de reglas.
4. La exportación y el retiro conservan archivos sin marcador administrado.
5. Ningún cliente se declara `VALIDADO EN CLIENTE REAL` sin una sesión real.
