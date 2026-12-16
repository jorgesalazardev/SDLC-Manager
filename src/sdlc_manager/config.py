from __future__ import annotations

import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, cast

from pydantic import Field, PrivateAttr, model_validator
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict
from pydantic_settings.sources import EnvSettingsSource

from .domain.catalog import Realm
from .domain.errors import ErrorCode, SdlcError
from .resources import resource_root, user_data_dir

DATABASE_FILE_NAME = "sdlc_manager.db"
# Referencias explicitas de SDLC_MANAGER_CATALOG_PATHS (D-40).
BUILTIN_PREFIX = "builtin:"
PROJECT_PREFIX = "project:"
# D-43: campos que deciden el catalogo y el ambito; el .env del proyecto no los fija salvo opt-in.
DOTENV_CATALOG_ENV = "SDLC_MANAGER_DOTENV_CATALOG"
OPT_IN_VALUE = "1"
REALM_FIELDS = frozenset({"catalog_paths", "data_dir", "database_url", "project_root"})
_BUILTIN_NAME = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")


class CatalogPathError(SdlcError):
    """Una entrada de SDLC_MANAGER_CATALOG_PATHS no es una raiz de confianza."""

    def __init__(self, value: str, reason: str) -> None:
        super().__init__(
            ErrorCode.CATALOG_INVALID,
            f"Ruta de catalogo no permitida ({value!r}): {reason}. Usa una ruta absoluta, "
            f"{BUILTIN_PREFIX}<nombre> o {PROJECT_PREFIX}<ruta relativa al proyecto>",
        )


class Settings(BaseSettings):
    """Configuracion de ejecucion sin dependencias de servicios externos."""

    model_config = SettingsConfigDict(
        env_prefix="SDLC_MANAGER_",
        env_file=".env",
        extra="ignore",
    )

    # Vacio significa "SQLite en el directorio de datos del usuario" (ver data_dir).
    database_url: str = ""
    # Sin valor se usa el directorio de datos del usuario de la plataforma.
    data_dir: Path | None = None
    policy_paths: list[str] = Field(default_factory=lambda: ["knowledge/rules"])
    # Raices del catalogo de un solo ambito (SPEC-013). Vacio: sin catalogo.
    catalog_paths: list[str] = Field(default_factory=list)
    workflow_template_path: str = "knowledge/sdlc/default.yaml"
    log_level: str = "WARNING"
    auto_migrate: bool = True
    project_root: Path = Field(default_factory=lambda: Path.cwd())

    # True si database_url vino de la configuracion; False si se calculo por defecto.
    _explicit_database_url: bool = PrivateAttr(default=False)

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        return (
            init_settings,
            env_settings,
            cast(PydanticBaseSettingsSource, _RealmSafeDotenv(dotenv_settings)),
            file_secret_settings,
        )

    @model_validator(mode="after")
    def _default_database_url(self) -> Settings:
        self._explicit_database_url = bool(self.database_url)
        if not self.database_url:
            self.database_url = _sqlite_url(self._data_directory())
        return self

    def database_url_for(self, realm: Realm | None) -> str:
        """URL de la base del ambito activo (D-39).

        Una URL explicita se respeta tal cual (la protege la marca de ambito). Por
        defecto, cada ambito usa su propia subcarpeta; sin catalogo, la ruta de siempre.
        """
        if self._explicit_database_url or realm is None:
            return self.database_url
        return _sqlite_url(self._data_directory() / realm.storage_dir)

    def _data_directory(self) -> Path:
        # Un valor vacio no cuenta; uno relativo se fija a ruta absoluta al arrancar.
        configured = self.data_dir if self.data_dir and str(self.data_dir) != "." else None
        return (configured or user_data_dir()).expanduser().resolve()

    @property
    def resource_root(self) -> Path:
        """Devuelve la raiz instalada que contiene migraciones y conocimiento."""
        return resource_root()

    def resolved_policy_paths(self) -> list[Path]:
        return [self.resolve_path(item) for item in self.policy_paths]

    def resolved_catalog_paths(self, values: list[str] | None = None) -> list[Path]:
        """Raices del catalogo, sin precedencia implicita del proyecto (D-40).

        A diferencia de resolve_path(), una ruta relativa nunca se busca en el proyecto
        ni en los recursos instalados: se rechaza. El catalogo de ejemplo se pide con
        builtin:<nombre> y un catalogo del proyecto solo con project:<ruta>.
        """
        return [self.resolve_catalog_path(item) for item in values or self.catalog_paths]

    def resolve_catalog_path(self, value: str) -> Path:
        if value.startswith(BUILTIN_PREFIX):
            name = value.removeprefix(BUILTIN_PREFIX)
            if not _BUILTIN_NAME.fullmatch(name):
                raise CatalogPathError(value, "nombre de catalogo incluido invalido")
            return self.resource_root / "knowledge" / name
        if value.startswith(PROJECT_PREFIX):
            return self._project_catalog(value)
        path = Path(value).expanduser()
        if not path.is_absolute():
            raise CatalogPathError(value, "las rutas relativas no se aceptan")
        return path

    def _project_catalog(self, value: str) -> Path:
        relative = Path(value.removeprefix(PROJECT_PREFIX))
        if not relative.parts or relative.is_absolute() or relative.anchor:
            raise CatalogPathError(value, "project: exige una ruta relativa al proyecto")
        root = self.project_root.expanduser().resolve()
        candidate = (root / relative).resolve()
        if not candidate.is_relative_to(root):
            raise CatalogPathError(value, "la ruta sale del proyecto")
        return candidate

    def resolve_path(self, value: str | Path) -> Path:
        path = Path(value)
        if path.is_absolute():
            return path
        project_path = self.project_root / path
        if project_path.exists():
            return project_path
        return self.resource_root / path


class _RealmSafeDotenv:
    """Fuente .env que omite los campos de catalogo y ambito salvo opt-in (D-43).

    El opt-in solo cuenta si SDLC_MANAGER_DOTENV_CATALOG=1 esta en el entorno del
    proceso; si viene en el propio .env, se ignora. Sin opt-in, los campos protegidos
    se quitan del mapa de variables del .env ANTES de que Pydantic los decodifique,
    de modo que un valor local mal formado tampoco impide arrancar.
    """

    def __init__(self, source: PydanticBaseSettingsSource) -> None:
        self.source = source

    def __call__(self) -> dict[str, Any]:
        if os.environ.get(DOTENV_CATALOG_ENV) != OPT_IN_VALUE:
            self._drop_protected()
        return dict(self.source())

    def _drop_protected(self) -> None:
        source = cast(EnvSettingsSource, self.source)
        names = self._protected_env_names(source)
        kept = {
            key: value
            for key, value in source.env_vars.items()
            if not _is_protected(key, names, source)
        }
        # Se reemplaza el mapa en vez de mutarlo: la fuente puede guardarlo como Mapping.
        cast(Any, self.source).env_vars = kept

    def _protected_env_names(self, source: EnvSettingsSource) -> frozenset[str]:
        """Nombres de variable (con prefijo, alias y mayusculas) de los campos protegidos."""
        fields = source.settings_cls.model_fields
        return frozenset(
            env_name
            for name in REALM_FIELDS
            for _, env_name, _ in source._extract_field_info(fields[name], name)
        )


def _is_protected(key: str, names: frozenset[str], source: EnvSettingsSource) -> bool:
    if key in names:
        return True
    delimiter = source.env_nested_delimiter
    return bool(delimiter) and any(key.startswith(f"{name}{delimiter}") for name in names)


def _sqlite_url(directory: Path) -> str:
    return f"sqlite:///{(directory / DATABASE_FILE_NAME).as_posix()}"


@lru_cache
def get_settings() -> Settings:
    return Settings()
