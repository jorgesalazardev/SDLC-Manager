"""Vinculacion proyecto-perfil en .sdlc-manager/config.json (SPEC-013, Requirement 7)."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

from ...domain.catalog import Catalog, Realm, StackProfile
from ...domain.errors import ErrorCode, SdlcError

STATE_DIR = ".sdlc-manager"
CONFIG_FILE = "config.json"
BINDING_KEY = "catalog"
ORGANIZATION_ID_KEY = "organization_id"
PROJECT_ID_KEY = "project_id"


def config_path(project_root: Path) -> Path:
    return project_root / STATE_DIR / CONFIG_FILE


def bind_profile(project_root: Path, catalog: Catalog, profile_id: str) -> dict[str, Any]:
    """Guarda el perfil del proyecto conservando la identidad existente (project_id)."""
    profile = catalog.approved_profile(profile_id)
    if profile is None or catalog.realm is None:
        raise SdlcError(
            ErrorCode.CATALOG_NOT_FOUND,
            f"El perfil {profile_id} no existe o no esta aprobado en el catalogo activo",
        )
    path = config_path(project_root)
    current = _read_config(path)
    previous = current.get(BINDING_KEY)
    if isinstance(previous, dict) and _binding_realm(previous) not in (None, catalog.realm):
        raise SdlcError(
            ErrorCode.CATALOG_REALM_MIXED,
            "El proyecto ya esta vinculado a un catalogo de otro ambito",
        )
    binding: dict[str, Any] = {"profile_id": profile.id, "kind": catalog.realm.kind.value}
    if catalog.realm.organization_id:
        binding[ORGANIZATION_ID_KEY] = catalog.realm.organization_id
    current[BINDING_KEY] = binding
    _write_config(path, current)
    return binding


def bound_profile(project_root: Path, catalog: Catalog) -> StackProfile | None:
    """Devuelve el perfil vinculado leyendo solo la configuracion de este proyecto.

    Si el proyecto esta vinculado a otro ambito, no devuelve nada (ADR 0015).
    """
    path = config_path(project_root)
    if not path.is_file():
        return None
    binding = _read_config(path).get(BINDING_KEY)
    if not isinstance(binding, dict) or _binding_realm(binding) != catalog.realm:
        return None
    profile_id = binding.get("profile_id")
    return catalog.approved_profile(profile_id) if isinstance(profile_id, str) else None


def bound_realm(project_root: Path) -> Realm | None:
    """Ambito al que esta vinculado el proyecto; None sin vinculacion valida (SPEC-015)."""
    config = _read_config(config_path(project_root))
    if BINDING_KEY not in config:
        return None
    binding = config[BINDING_KEY]
    realm = _binding_realm(binding) if isinstance(binding, dict) else None
    if realm is None:
        raise SdlcError(ErrorCode.INVALID_ARGUMENT, "Vinculacion del catalogo invalida")
    return realm


def bound_project_id(project_root: Path) -> str | None:
    """project_id de .sdlc-manager/config.json; None si no existe o no lo declara."""
    value = _read_config(config_path(project_root)).get(PROJECT_ID_KEY)
    return value if isinstance(value, str) and value else None


class ProjectBinding:
    """Adaptador de ProjectConfigReader sobre la raiz del proyecto de la instancia."""

    def __init__(self, project_root: Path) -> None:
        self._project_root = project_root

    def project_id(self) -> str | None:
        return bound_project_id(self._project_root)

    def bound_profile(self, catalog: Catalog) -> StackProfile | None:
        return bound_profile(self._project_root, catalog)


def _binding_realm(binding: dict[str, Any]) -> Realm | None:
    try:
        return Realm.model_validate(
            {"kind": binding.get("kind"), ORGANIZATION_ID_KEY: binding.get(ORGANIZATION_ID_KEY)},
            strict=False,
        )
    except ValueError:
        return None


def _reject_symlinks(path: Path) -> None:
    # No se sigue un .sdlc-manager o config.json enlazado fuera del proyecto.
    if path.is_symlink() or path.parent.is_symlink():
        raise SdlcError(
            ErrorCode.INVALID_ARGUMENT,
            f"{STATE_DIR}/{CONFIG_FILE} no puede ser un enlace simbolico",
        )


def _read_config(path: Path) -> dict[str, Any]:
    _reject_symlinks(path)
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        # UnicodeDecodeError: un archivo no UTF-8 recibe el mismo rechazo estable (D-10);
        # el archivo no se reescribe.
        raise SdlcError(
            ErrorCode.INVALID_ARGUMENT, f"{STATE_DIR}/{CONFIG_FILE} no es JSON UTF-8 valido"
        ) from error
    if not isinstance(data, dict):
        raise SdlcError(
            ErrorCode.INVALID_ARGUMENT, f"{STATE_DIR}/{CONFIG_FILE} debe ser un objeto JSON"
        )
    return data


def _write_config(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    content = json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    mode = path.stat().st_mode & 0o777 if path.exists() else 0o644
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=path.parent, delete=False, suffix=".tmp"
    ) as handle:
        handle.write(content)
        temporary = Path(handle.name)
    os.chmod(temporary, mode)
    os.replace(temporary, path)
