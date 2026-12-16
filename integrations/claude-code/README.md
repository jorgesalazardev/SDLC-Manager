# Integración con Claude Code

## Estado

- MCP stdio: **IMPLEMENTADO**.
- Instrucciones persistentes: **IMPLEMENTADO** mediante plantilla `CLAUDE.md`.
- Wrapper manual de eventos: **PROBADO CON MOCK**.
- Cliente Claude Code real: **NO VALIDADO EN CLIENTE REAL**.
- Hook `PreToolUse` y enforcement: **NO ACTIVADO**.

## Instalación MCP

### Con `uvx` (recomendado, sin clonar)

Use la ruta absoluta de `uvx` (`which uvx`) y fije la versión con una etiqueta:

```bash
claude mcp add sdlc-manager -- /ruta/absoluta/a/uvx --from git+https://github.com/jorgesalazardev/SDLC-Manager@v0.1.0 sdlc-manager
```

O deje que el instalador escriba la configuración con ese mismo origen:

```bash
/ruta/absoluta/a/uvx --from git+https://github.com/jorgesalazardev/SDLC-Manager@v0.1.0 \
  sdlc-manager integrations install claude-code --project-id UUID_DEL_PROYECTO
```

La base SQLite queda en el directorio de datos del usuario
(`~/.local/share/sdlc-manager/` en Linux); no depende del directorio del proyecto.

### Modo desarrollo (desde un clon local)

Revisar `.mcp.json.example` y combinarlo con el `.mcp.json` del proyecto sin
sobrescribir entradas existentes; si ya existe `mcpServers`, agregue solo la
entrada `"sdlc-manager"`. Reemplace `/ruta/absoluta/a/uv` por la salida de
`which uv` y `/ruta/absoluta/a/SDLC-Manager` por la raíz del repositorio. La
instalación interactiva equivalente es:

```bash
claude mcp add sdlc-manager -- /ruta/absoluta/a/uv run --directory /ruta/absoluta/a/SDLC-Manager --frozen sdlc-manager
```

La instalación aditiva del proyecto puede realizarse con:

```bash
uv run sdlc-manager integrations plan claude-code
uv run sdlc-manager integrations install claude-code --project-id UUID_DEL_PROYECTO
```

El hook `PostToolUse` entrega el resultado como `hookSpecificOutput` con
`additionalContext`. No bloquea operaciones; para retirarlo se usa
`uv run sdlc-manager integrations uninstall claude-code`.

## Instrucciones y hooks

Copiar selectivamente `CLAUDE.md.example` a las instrucciones del proyecto.
Claude Code documenta hooks `PreToolUse` capaces de bloquear, pero esta entrega
no incluye una configuración ejecutable porque no fue probada contra una
instalación real. Una futura configuración debe traducir 30 a bloqueo y 50/51 a
error, sin convertirlos en éxito.

## Referencias oficiales

- [Claude Code MCP](https://docs.anthropic.com/en/docs/claude-code/mcp)
- [Claude Code hooks](https://docs.anthropic.com/en/docs/claude-code/hooks)
- [Claude Code memory](https://docs.anthropic.com/en/docs/claude-code/memory)
- [Claude Code skills](https://docs.anthropic.com/en/docs/claude-code/skills)
