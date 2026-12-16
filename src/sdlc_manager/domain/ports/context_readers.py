from __future__ import annotations

from typing import Any, Protocol

from ..catalog import Catalog, StackProfile


class SddnxpContextReader(Protocol):
    """Contrato de lectura opcional para enriquecer un evento procesado."""

    def read(self) -> dict[str, Any] | None:
        """Devuelve metadatos locales sin cambiar el estado externo."""


class ProjectConfigReader(Protocol):
    """Lee .sdlc-manager/config.json del proyecto de la instancia (solo lectura)."""

    def project_id(self) -> str | None:
        """project_id declarado, sin validar; None si no hay configuracion."""

    def bound_profile(self, catalog: Catalog) -> StackProfile | None:
        """Perfil aprobado vinculado en el ambito del catalogo; None si no hay."""
