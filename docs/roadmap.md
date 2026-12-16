# Roadmap

La dirección vigente está en [`docs/vision.md`](vision.md) y en la épica
[`SPEC-011`](../.sdd/specs/sdlc-companion-direction/requirements.md). Las
secciones siguientes distinguen lo implementado, lo confirmado y lo propuesto.

## V1 — MVP implementado

- Servidor MCP por `stdio`.
- Reglas YAML deterministas.
- Experiencias, evidencias y evaluaciones SQLite.
- Migraciones Alembic.
- Docker con persistencia local.

## V2 — Automatización explícita y compañero de ingeniería

Estado: SPEC-010 está en `main` desde que se fusionó la PR #24 (2026-12-08), con tareas abiertas (D-07). Reorientado a
partir del 8 de diciembre de 2026.

Implementado o en curso:

- Procesador de eventos, CLI universal y adaptadores por proveedor (SPEC-004, SPEC-005, SPEC-006, SPEC-008).
- Integración con proveedores (SPEC-010): ningún cliente validado de punta a punta.

Confirmado (acordado el 8 de diciembre de 2026):

- Orden de clientes: Kiro en el trabajo primero, Codex después, Claude Code cuando exista licencia; OpenCode en pausa (ADR 0016 y 0017).
- Separación estricta entre ámbito de organización y ámbito personal (ADR 0015).
- Prerrequisitos antes de funcionalidad nueva (SPEC-012).

Propuesto (sin aprobar):

- SPEC-012 — Prerrequisitos del MCP: nombre canónico de evento y errores estructurados.
- SPEC-016 — Robustez del núcleo: errores visibles en el procesador de eventos, una transacción por caso de uso y transporte `stdio` oficial (D-09).
- SPEC-017 — Distribución con `uvx` sin clonar (estilo MCP de AWS), base en el directorio de datos del usuario e instalador con ruta absoluta; PyPI como fase posterior.
- SPEC-013 — Catálogo por ámbito, perfil de stack, steerings y skills; recursos y prompts MCP de solo lectura y CLI `catalog validate` / `catalog bind` (implementada en `feat/spec-013-catalog`, pendiente de PR).
- SPEC-014 — Herramienta `get_task_context`.
- SPEC-015 — Exportación nativa a Kiro, Codex y Claude Code, y validación de punta a punta por cliente.

Orden de entrega: SPEC-012, SPEC-016, SPEC-017, SPEC-013, SPEC-014, SPEC-015 (Kiro Crew), SPEC-015 (Codex). Jorge confirmó el 2026-12-13 avanzar en este orden, con SPEC-016 después de SPEC-012 y antes de SPEC-013. El 2026-12-14 agregó SPEC-017 (distribución con `uvx`) después de SPEC-016 y antes de SPEC-013.

## V3 — Paquetes por organización y equipo

- Knowledge Packs por organización, equipo y aplicación.
- Integración controlada con gestores de trabajo.
- Versionado, prioridades y excepciones autorizadas.

Relación con V2: el catálogo por ámbito de SPEC-013 es el primer paso (un catálogo
por ámbito, sin herencia). V3 agrega varios paquetes, prioridades, excepciones y
herencia solo si hacen falta.

## V4 — Distribución genérica

- Configuración guiada para nuevas organizaciones.
- Administración controlada de paquetes y aprobaciones.
- Adaptadores adicionales para CI/CD.

## Pausado o fuera de alcance por ahora

- OpenCode: en pausa; se conserva el código, no se amplía (ADR 0016).
- HTTP y autenticación: fuera de alcance (D-02 aceptada: solo `stdio`); SQLite sigue siendo la base.

## Decisiones pendientes que afectan al roadmap

Licencia (D-04) y cierre de SPEC-010 (D-07). El
registro completo, con las aceptadas D-01, D-02, D-03, D-06 y D-08 y la resuelta
D-05 (Dependabot), está en `docs/vision.md`, sección 7.
