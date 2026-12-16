from __future__ import annotations

from pathlib import Path

import pytest

from sdlc_manager.config import Settings
from sdlc_manager.infrastructure.container import ApplicationContainer, build_container


@pytest.fixture(autouse=True)
def isolated_user_dirs(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> Path:
    """Aisla HOME y el directorio de datos: el instalador de Kiro escribe la config global."""
    home = tmp_path_factory.mktemp("home")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))  # Path.home() en Windows
    monkeypatch.setenv("XDG_DATA_HOME", str(home / ".local" / "share"))
    monkeypatch.delenv("SDLC_MANAGER_DATA_DIR", raising=False)
    monkeypatch.delenv("SDLC_MANAGER_DATABASE_URL", raising=False)
    return home


@pytest.fixture
def container(tmp_path: Path) -> ApplicationContainer:
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'test.db'}",
        policy_paths=[str(Path(__file__).parents[1] / "knowledge" / "rules")],
        project_root=Path(__file__).parents[1],
    )
    return build_container(settings)


PERSONAL_MANIFEST = 'id: test-personal\nkind: personal\nversion: "1.0.0"\n'


@pytest.fixture
def make_catalog(tmp_path: Path):
    """Crea un catalogo ficticio: make_catalog("nombre", {"ruta/relativa": "texto"})."""

    def factory(
        name: str = "catalog",
        files: dict[str, str] | None = None,
        manifest: str | None = PERSONAL_MANIFEST,
    ) -> Path:
        root = tmp_path / name
        root.mkdir(parents=True, exist_ok=True)
        if manifest is not None:
            (root / "catalog.yaml").write_text(manifest, encoding="utf-8")
        for relative, content in (files or {}).items():
            path = root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        return root

    return factory
