# ADR-0018: Distribución con uvx y datos en el directorio del usuario

## Estado

Propuesta, con la dirección aprobada por el mantenedor el 2026-12-14 (SPEC-017).
Las decisiones abiertas son D-27 a D-32 de SPEC-017.

## Contexto

SDLC Manager solo funcionaba desde un clon: el wheel no arrancaba (faltaba
`alembic.ini`), la base SQLite dependía del directorio desde el que el cliente
lanzaba el proceso y el instalador escribía `uv` sin ruta, que las apps de
escritorio no encuentran. Los servidores MCP de AWS se distribuyen con
`uvx <paquete>@latest`, sin clonar y con el entorno en la caché de uv.

## Decisión

1. **Fase 1:** distribuir con `uvx --from git+https://github.com/jorgesalazardev/SDLC-Manager@<etiqueta> sdlc-manager`.
2. **Fase 2 (posterior):** publicar en PyPI para `uvx sdlc-manager@latest`.
3. Políticas y migraciones viajan dentro del paquete (`sdlc_manager/_resources`)
   y se localizan con `importlib.resources`.
4. La base vive en el directorio de datos del usuario (XDG en Linux), con
   `SDLC_MANAGER_DATA_DIR` y `SDLC_MANAGER_DATABASE_URL` como sobrescrituras.
5. El instalador escribe la ruta absoluta de `uvx` y el mismo origen con el que
   se instaló (PEP 610). Kiro se registra en la configuración global.
6. El clon con `uv run --directory` queda como modo desarrollo.

## Consecuencias

- Instalar no requiere clonar ni conocer la estructura del repositorio.
- Los datos no se dispersan por los proyectos; una base anterior del modo
  desarrollo hay que copiarla a mano (D-28).
- Cada versión necesita una etiqueta git (D-27).
- Docker no cambia: fija `SDLC_MANAGER_DATABASE_URL` (ADR-0005).

## Alternativas descartadas

- `pipx`: mismo resultado, pero `uv` ya es la herramienta del proyecto.
- `platformdirs`: dependencia nueva para una función de 15 líneas.
- Publicar ya en PyPI: falta la licencia (D-04) y aislar el paquete `integrations`.
- Mover `knowledge/` y `migrations/` dentro de `src/`: diff grande sin beneficio
  frente a `force-include`.
