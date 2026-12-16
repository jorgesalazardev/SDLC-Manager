from __future__ import annotations

import json
import shutil
from collections.abc import Callable
from importlib import metadata
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

PACKAGE_NAME = "sdlc-manager"
LAUNCHER_NAMES = frozenset({"uv", "uvx", "uv.exe", "uvx.exe", PACKAGE_NAME})

Which = Callable[[str], str | None]


def runtime_command(
    checkout: Path | None,
    *,
    which: Which | None = None,
    source: str | None = None,
) -> list[str]:
    """Comando que los clientes MCP y los hooks usan para lanzar SDLC Manager.

    - Modo desarrollo (corre desde un clon): `uv --project <clon> run --frozen`.
    - Modo distribuido (wheel instalado con uvx): `uvx --from <origen> sdlc-manager`,
      con el mismo origen con el que se instalo (git, wheel o PyPI).

    Siempre que se encuentren, `uv` y `uvx` se escriben con ruta absoluta: las
    aplicaciones de escritorio (Kiro Crew, por ejemplo) no heredan el PATH del shell.
    """
    which = which or shutil.which
    if checkout is not None:
        return [which("uv") or "uv", "--project", str(checkout), "run", "--frozen", PACKAGE_NAME]
    spec = source or install_source()
    uvx = which("uvx")
    if uvx:
        return [uvx, "--from", spec, PACKAGE_NAME]
    uv = which("uv")
    if uv:
        return [uv, "tool", "run", "--from", spec, PACKAGE_NAME]
    return ["uvx", "--from", spec, PACKAGE_NAME]


def install_source(distribution: metadata.Distribution | None = None) -> str:
    """Reconstruye el origen de instalacion a partir de `direct_url.json` (PEP 610)."""
    try:
        dist = distribution or metadata.distribution(PACKAGE_NAME)
    except metadata.PackageNotFoundError:
        return PACKAGE_NAME
    raw = dist.read_text("direct_url.json")
    data = _load_object(raw) if raw else {}
    url = data.get("url")
    if isinstance(url, str) and url:
        safe_url = strip_credentials(url)
        vcs = data.get("vcs_info")
        subdirectory = data.get("subdirectory")
        suffix = f"#subdirectory={subdirectory}" if isinstance(subdirectory, str) else ""
        if isinstance(vcs, dict) and vcs.get("vcs") == "git":
            reference = vcs.get("requested_revision") or vcs.get("commit_id")
            base = f"git+{safe_url}@{reference}" if reference else f"git+{safe_url}"
            return base + suffix
        return f"{PACKAGE_NAME} @ {safe_url}{suffix}"
    return f"{PACKAGE_NAME}=={dist.version}"


def strip_credentials(url: str) -> str:
    """Quita usuario y token de una URL HTTP(S) para no escribirlos en la configuracion.

    En HTTP(S) el usuario suele ser un token (`https://<token>@github.com`). En SSH
    (`ssh://git@host`) el usuario no es secreto y se conserva.
    """
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or (parts.username is None and parts.password is None):
        return url
    host = parts.hostname or ""
    netloc = f"{host}:{parts.port}" if parts.port else host
    return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))


def is_managed_launcher(entry: object) -> bool:
    """Reconoce una entrada MCP de SDLC Manager escrita por cualquier version.

    Sirve para actualizar (cambiar de version o pasar del clon a uvx) sin pedir
    al usuario que edite el JSON a mano. Una entrada ajena no cumple el patron.
    """
    if not isinstance(entry, dict):
        return False
    command = entry.get("command")
    args = entry.get("args", [])
    if isinstance(command, list):
        tokens = command
    elif isinstance(command, str) and isinstance(args, list):
        tokens = [command, *args]
    else:
        return False
    if not tokens or not all(isinstance(token, str) for token in tokens):
        return False
    launcher = tokens[0].replace("\\", "/").rsplit("/", 1)[-1]
    return launcher in LAUNCHER_NAMES and tokens[-1] == PACKAGE_NAME


def _load_object(raw: str) -> dict[str, object]:
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}
