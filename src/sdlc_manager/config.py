from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from .resources import resource_root, user_data_dir

DATABASE_FILE_NAME = "sdlc_manager.db"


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
    workflow_template_path: str = "knowledge/sdlc/default.yaml"
    log_level: str = "WARNING"
    auto_migrate: bool = True
    project_root: Path = Field(default_factory=lambda: Path.cwd())

    @model_validator(mode="after")
    def _default_database_url(self) -> Settings:
        if not self.database_url:
            # Un valor vacio no cuenta; uno relativo se fija a ruta absoluta al arrancar.
            configured = self.data_dir if self.data_dir and str(self.data_dir) != "." else None
            directory = (configured or user_data_dir()).expanduser().resolve()
            self.database_url = f"sqlite:///{(directory / DATABASE_FILE_NAME).as_posix()}"
        return self

    @property
    def resource_root(self) -> Path:
        """Devuelve la raiz instalada que contiene migraciones y conocimiento."""
        return resource_root()

    def resolved_policy_paths(self) -> list[Path]:
        return [self.resolve_path(item) for item in self.policy_paths]

    def resolve_path(self, value: str | Path) -> Path:
        path = Path(value)
        if path.is_absolute():
            return path
        project_path = self.project_root / path
        if project_path.exists():
            return project_path
        return self.resource_root / path


@lru_cache
def get_settings() -> Settings:
    return Settings()
