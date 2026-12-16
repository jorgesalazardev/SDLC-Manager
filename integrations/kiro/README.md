# Integración con Kiro

## Estado

- MCP stdio: **IMPLEMENTADO**.
- Adaptador `PostFileSave` instalado: **VALIDADO CON PRUEBA DE CONTRATO REAL**.
- Cliente Kiro real: **PARTIAL**; una sesión autenticada ejecutó el hook real,
  recuperó una experiencia y produjo stdout contextual con código 0, pero la
  respuesta final no confirmó que el agente lo hubiera recibido.
- Enforcement automático: **NO ACTIVADO**.

Kiro documenta hooks de archivo y hooks de herramienta. El instalador agrega un
hook `PostFileSave` valido en JSON. El hook ejecuta el adaptador con el Python
administrado por `uv`; su salida estandar se agrega al contexto del agente y
solo presenta recomendaciones. No debe interpretarse como un bloqueo.

## MCP

Los ejemplos existentes son:

- `mcp.uvx.example.json`: **recomendado**, sin clonar el repositorio (SPEC-017).
- `mcp.native.example.json`: modo desarrollo, desde un clon.
- `mcp.docker.example.json`

El servidor MCP se registra en la configuración **global** de Kiro,
`~/.kiro/settings/mcp.json`: Kiro Crew no carga servidores de proyecto y el
servidor no depende del proyecto. Agregue solo la entrada `sdlc-manager`; no
sobrescriba configuraciones del usuario.

Para instalar la integración de un proyecto (MCP global más hooks del proyecto):

```bash
cd /ruta/al/proyecto
/ruta/absoluta/a/uvx --from git+https://github.com/jorgesalazardev/SDLC-Manager@v0.1.0 \
  sdlc-manager integrations plan kiro
/ruta/absoluta/a/uvx --from git+https://github.com/jorgesalazardev/SDLC-Manager@v0.1.0 \
  sdlc-manager integrations install kiro --project-id UUID_DEL_PROYECTO
```

El instalador:

- Escribe `mcpServers.sdlc-manager` en `~/.kiro/settings/mcp.json` con la ruta
  absoluta de `uvx` y el mismo origen (`--from`) con el que se ejecutó, y
  conserva las demás entradas. Si ya había una entrada de otra versión de SDLC
  Manager, la actualiza con respaldo y conserva `autoApprove`.
- Agrega en el proyecto los hooks de `PostFileSave` y `PromptSubmit`
  (`.kiro/hooks/sdlc-manager-file-save.json`). Ambos son informativos.
- Advierte, sin modificarlos, si existe una entrada `sdlc-manager` en
  `<proyecto>/.kiro/settings/mcp.json` (Kiro la prioriza sobre la global) o en
  la copia propia de Crew (`~/.kiro/crew/mcp.json`).

Para retirar los hooks del proyecto (la entrada MCP global se conserva porque
la comparten todos los proyectos):

```bash
uvx --from ... sdlc-manager integrations uninstall kiro
uvx --from ... sdlc-manager integrations uninstall kiro --scope user   # retira la entrada global
```

En modo desarrollo use `uv run sdlc-manager ...` desde la raíz del clon; el
instalador escribe entonces `/ruta/absoluta/a/uv --project <clon> run --frozen sdlc-manager`.

## Kiro Crew

Validado manualmente en Kiro Crew 0.15.0 (2026-12-13).

### Con `uvx` (recomendado)

Use [`mcp.uvx.example.json`](mcp.uvx.example.json) con la ruta absoluta de
`uvx` (`which uvx`) o ejecute `integrations install kiro`, que la escribe en
la configuración global. No necesita clon ni `--directory`; la base vive en
`~/.local/share/sdlc-manager/`. Crew necesita `git` en su `PATH` (normalmente
`/usr/bin`) para descargar el paquete la primera vez.

### Modo desarrollo (desde un clon local)

Use la configuración
nativa de [`mcp.native.example.json`](mcp.native.example.json) con rutas
absolutas.

Checklist de registro (aplica a ambos modos, salvo el punto 4):

1. **Registro global.** Kiro Crew no carga los MCP definidos a nivel de
   proyecto. Registre el servidor en `~/.kiro/settings/mcp.json` o desde el
   panel **Personalizar → Servidores MCP**.
2. **Solo la entrada.** Agregue únicamente `"sdlc-manager": { ... }` dentro del
   `mcpServers` existente. Pegar el bloque completo `{"mcpServers": {...}}`
   crea un servidor anidado llamado `mcpServers`; Crew lo registra como
   `MCP probe failed [mcpServers]: no command configured` y lo mueve a
   `~/.kiro/crew/mcp-quarantine.json`.
3. **Ruta absoluta de `uvx` o `uv`.** Las aplicaciones de escritorio no heredan el
   `PATH` de la terminal (`~/.local/bin`). Use la salida de `which uvx` (o
   `which uv` en modo desarrollo), por ejemplo `/home/USUARIO/.local/bin/uvx`.
   Si `command` queda sin resolver, el servidor no arranca.
4. **`--directory` (solo modo desarrollo).** Incluya `--directory /ruta/absoluta/a/SDLC-Manager`;
   Crew no lanza el proceso desde la raíz del repositorio.
5. **Reinicio.** Después de editar la configuración, cierre Crew por completo y
   vuelva a abrirlo.

Solución de problemas:

- **Aparece "Desactivado" y "Probar" no hace nada.** Crew mantiene su propia
  copia en `~/.kiro/crew/mcp.json` con el flag `disabled`. Guardar el JSON en
  el panel conserva el estado activado/desactivado. Actívelo desde el panel o,
  con Crew cerrado, cambie `"disabled": false` en esa copia y vuelva a abrir
  Crew.
- **Logs (Linux).** `~/.config/kirocrew-desktop/logs/gateway-launch.log` y
  `~/.kiro/crew/gateway.log`.
- **Probar fuera del cliente.** El servidor ejecuta las migraciones al
  arrancar. Desde cualquier directorio:

  ```bash
  printf '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"t","version":"1"}}}\n' | /ruta/absoluta/a/uvx --from git+https://github.com/jorgesalazardev/SDLC-Manager@v0.1.0 sdlc-manager
  ```

  En modo desarrollo: `... | /ruta/absoluta/a/uv run --directory /ruta/absoluta/a/SDLC-Manager --frozen sdlc-manager`.

  La respuesta debe incluir `serverInfo` con el nombre `sdlc-manager`.
- **Criterios de éxito en Crew.** El servidor aparece **En línea** con 21
  herramientas. Un argumento inválido (por ejemplo un UUID como `"abc"`)
  devuelve un error JSON con `error_code: INVALID_ARGUMENT`, `message` y
  `retryable`. Kiro Crew antepone `MCP tool error:` al texto; ese prefijo lo
  agrega el cliente.

## Hook instalado

1. Crear o recuperar el proyecto local y usar su UUID en `--project-id`.
2. Ejecutar `integrations plan` y revisar el cambio antes de instalarlo.
3. Instalar la integración desde la raíz del proyecto destino.
4. Verificar que el comando instalado sea accesible desde el entorno del
   proyecto. En un checkout el instalador usa `uv --project` con ruta
   absoluta; instalado con `uvx` usa `uvx --from <origen> sdlc-manager`.
5. Confirmar el comportamiento en una sesión Kiro antes de considerarlo
   validado en cliente real.

El archivo `hooks/sdlc-file-save.example.json` continúa desactivado y sirve
como referencia manual. El archivo instalado por el integrador se escribe en
`.kiro/hooks/sdlc-manager-file-save.json` y se retira de forma selectiva.

El adaptador acepta el JSON del hook, lee `path`, `file_path` o `filePath`,
genera un `event_id` estable y ejecuta `sdlc-manager event process --stdin`.
Cuando existen recomendaciones, imprime texto contextual por `stdout` y
termina con código 0. En la prueba real el hook produjo la recomendación y
Kiro marcó la ejecución como completada, pero la respuesta final no confirmó
la recepción del contexto. No accede a producción ni lee el contenido del
archivo.

## Códigos de salida

`PostFileSave` no bloquea. El adaptador convierte los códigos 10, 20 y 30 en
código 0 para que Kiro pueda agregar el texto de `stdout` al contexto. Los
códigos 40, 50 y 51 se conservan como rechazo o error; nunca como éxito. Para
una futura integración `PreToolUse`, el cliente debe mapear 30 a bloqueo
únicamente después de una prueba autorizada.

## Referencias oficiales

- [Kiro Hooks](https://kiro.dev/docs/hooks/)
- [Kiro acciones de hooks](https://kiro.dev/docs/hooks/actions/)
- [Kiro tipos de hooks](https://kiro.dev/docs/hooks/types/)
- [Kiro MCP en CLI](https://kiro.dev/docs/cli/mcp/)
