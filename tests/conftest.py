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


# Catalogo ficticio con todas las piezas que cubre la exportacion nativa (SPEC-015).
EXPORT_CATALOG_FILES = {
    "profiles/java-api.yaml": (
        'id: java-api\nname: API Java\nversion: "1.0.0"\nstatus: approved\n'
        'language: { name: java, version: "21" }\nframeworks: [quarkus]\nbuild: maven\n'
        "testing: [junit5]\nci: gitlab-ci\ncloud: aws\n"
        "preferences: [MARCA-PERFIL-PREFIERE]\navoid: [MARCA-PERFIL-EVITA]\n"
    ),
    "profiles/draft-profile.yaml": (
        'id: draft-profile\nname: Borrador\nversion: "0.1.0"\nstatus: draft\n'
        "language: { name: python }\n"
    ),
    "steerings/team-always.md": (
        '---\nid: team-always\ntitle: Reglas del equipo\nversion: "1.0.0"\nstatus: approved\n'
        "inclusion: always\n---\nMARCA-TEAM-ALWAYS\n"
    ),
    "steerings/api-rest.md": (
        '---\nid: api-rest\ntitle: REST\nversion: "1.0.0"\nstatus: approved\n'
        'inclusion: fileMatch\nfileMatchPattern: ["**/*Resource.java"]\n'
        "applies_to: { profiles: [java-api], phases: [development] }\n---\nMARCA-API-REST\n"
    ),
    "steerings/api-always.md": (
        '---\nid: api-always\ntitle: API siempre\nversion: "1.0.0"\nstatus: approved\n'
        "inclusion: always\napplies_to: { profiles: [java-api] }\n---\nMARCA-API-ALWAYS\n"
    ),
    "steerings/sec-auto.md": (
        '---\nid: sec-auto\ntitle: Seguridad\nversion: "1.0.0"\nstatus: approved\n'
        "inclusion: auto\nname: sec-auto\ndescription: Revisar secretos\n---\nMARCA-SEC-AUTO\n"
    ),
    "steerings/notes-manual.md": (
        '---\nid: notes-manual\ntitle: Notas\nversion: "1.0.0"\nstatus: approved\n'
        "inclusion: manual\n---\nMARCA-NOTES-MANUAL\n"
    ),
    "steerings/idea-draft.md": (
        '---\nid: idea-draft\ntitle: Idea\nversion: "0.1.0"\nstatus: draft\n'
        "inclusion: always\n---\nMARCA-BORRADOR\n"
    ),
    "skills/review/SKILL.md": (
        "---\nname: review\ndescription: Revisa cambios\nlicense: MIT\n"
        "metadata:\n  status: approved\n---\nMARCA-SKILL-REVIEW\n"
    ),
    "skills/review/scripts/run.sh": "echo no-se-exporta\n",
    "skills/draft-skill/SKILL.md": (
        "---\nname: draft-skill\ndescription: Borrador\nmetadata:\n  status: draft\n---\n"
        "MARCA-SKILL-BORRADOR\n"
    ),
    "skills/no-status/SKILL.md": (
        "---\nname: no-status\ndescription: Sin estado\n---\nMARCA-SKILL-SIN-ESTADO\n"
    ),
}


@pytest.fixture
def export_catalog(make_catalog):
    """Raiz de un catalogo completo para exportar; overrides cambia o agrega archivos."""

    def factory(
        name: str = "export-catalog",
        overrides: dict[str, str] | None = None,
        manifest: str = PERSONAL_MANIFEST,
    ) -> Path:
        return make_catalog(name, {**EXPORT_CATALOG_FILES, **(overrides or {})}, manifest)

    return factory
