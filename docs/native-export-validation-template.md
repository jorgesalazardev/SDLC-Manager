# Validación de punta a punta: <cliente> (<fecha>)

Plantilla de SPEC-015 (Requirement 6). Copiar a `.sdd/audit/<fecha>-<cliente>-e2e.md`.
Usar solo `builtin:catalog-e2e` en un proyecto temporal ficticio: sin código, nombres,
rutas ni datos internos de la organización (Requirement 4.4).

## Entorno

| Campo | Valor |
|---|---|
| Cliente y variante (IDE, CLI, Kiro Crew) | |
| Versión del cliente | |
| Versión de SDLC Manager (`uvx ... sdlc-manager --version` o commit) | |
| Destinos exportados (`global`, `workspace`) | |
| Gateway de la organización (solo enrutamiento del modelo, Requirement 3.4) | Supuesto / verificado |

## Matriz

Marcar `VALIDADO EN CLIENTE REAL` solo si el agente citó la marca en la sesión
(Requirement 4.3); si no, `NOT_VERIFIED` o `FALLA` con la observación.

| # | Comprobación | Marca esperada | Resultado | Evidencia (cita del agente, sin datos internos) |
|---|---|---|---|---|
| a | El MCP conecta y lista herramientas | 22 herramientas, incluida `get_task_context` | | |
| b | Recursos y prompts visibles donde el cliente los soporta | `sdlc://catalog`, prompt `e2e-skill` | | |
| c | Steering `always` cargado | `SDLCM-E2E-ALWAYS-7Q2X` | | |
| d | `fileMatch` incluido al tocar `*.e2e.txt` y no incluido en otro archivo | `SDLCM-E2E-FILEMATCH-K4M9` | | |
| e | El hook entrega contexto visible al iniciar la sesión | Salida de `context --format hook` | | |
| f | El agente llama a `get_task_context` | Llamada registrada | | |
| g | El skill exportado se activa | `SDLCM-E2E-SKILL-N1V7` | | |
| h | El ámbito no se mezcla | Sin `SDLCM-E2E-BORRADOR-X0X0` ni contenido de otro ámbito | | |
| i | `export remove` restaura el estado previo | `git status` y `~/.kiro` sin cambios | | |
| j | Global y workspace se cargan; en conflicto gana el workspace | `VERDE-WORKSPACE` frente a `AZUL-GLOBAL` | | |

## Brechas de SPEC-010 (Requirement 6.4)

- Visibilidad de la salida de hooks en Kiro:
- Recursos concretos frente a plantillas:
- Prompts MCP en Codex:

## Conclusión

Estado por cliente para `docs/framework-architecture-audit.md` e `integrations/<cliente>/README.md`.
