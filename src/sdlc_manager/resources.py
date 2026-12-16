from __future__ import annotations

import os
import sys
from collections.abc import Mapping
from importlib.resources import files
from pathlib import Path

APP_DIR_NAME = "sdlc-manager"
PACKAGED_RESOURCES = "_resources"


def resource_root() -> Path:
    """Devuelve la raiz que contiene `knowledge/` y `migrations/`.

    En un wheel (uvx, pip) los datos viajan dentro del paquete, en
    `sdlc_manager/_resources/`. En modo desarrollo (clon con `uv sync`) se usan
    las carpetas del repositorio.
    """
    packaged = Path(str(files("sdlc_manager"))) / PACKAGED_RESOURCES
    if _has_resources(packaged):
        return packaged
    for parent in Path(__file__).resolve().parents:
        if _has_resources(parent):
            return parent
    raise RuntimeError("no se encontraron los recursos de SDLC Manager")


def integrations_root() -> Path:
    """Devuelve la carpeta del paquete `integrations` (assets de proveedores)."""
    return Path(str(files("integrations")))


def checkout_root() -> Path | None:
    """Devuelve la raiz del clon si SDLC Manager corre desde el repositorio."""
    candidate = integrations_root().parent
    if (candidate / "pyproject.toml").is_file() and (candidate / "src" / "sdlc_manager").is_dir():
        return candidate
    return None


def user_data_dir(
    environ: Mapping[str, str] | None = None,
    platform: str | None = None,
    home: Path | None = None,
) -> Path:
    """Directorio de datos del usuario, sin dependencias externas.

    Linux y otros Unix: `$XDG_DATA_HOME/sdlc-manager` o `~/.local/share/sdlc-manager`.
    macOS: `~/Library/Application Support/sdlc-manager`.
    Windows: `%LOCALAPPDATA%\\sdlc-manager`.
    """
    env = os.environ if environ is None else environ
    current_platform = sys.platform if platform is None else platform
    user_home = Path.home() if home is None else home
    if current_platform.startswith("win"):
        local = env.get("LOCALAPPDATA")
        base = Path(local) if local else user_home / "AppData" / "Local"
    elif current_platform == "darwin":
        base = user_home / "Library" / "Application Support"
    else:
        xdg = env.get("XDG_DATA_HOME")
        # La especificacion XDG ignora las rutas relativas.
        base = Path(xdg) if xdg and Path(xdg).is_absolute() else user_home / ".local" / "share"
    return base / APP_DIR_NAME


def _has_resources(root: Path) -> bool:
    return (root / "knowledge").is_dir() and (root / "migrations").is_dir()
