"""SPEC-013 Requirement 7: vinculacion proyecto-perfil sin leer otros proyectos."""

from __future__ import annotations

import io
import json
import os
import stat
from pathlib import Path

import pytest

from sdlc_manager.domain.errors import ErrorCode, SdlcError
from sdlc_manager.infrastructure.catalog.binding import bind_profile, bound_profile, config_path
from sdlc_manager.infrastructure.catalog.loader import CatalogLoader

UTF8 = "utf-8"
JAVA_PROFILE = "java-quarkus-gitlab"
PROFILE_ID_KEY = "profile_id"
BINDING_KEY = "catalog"
DEMO = Path(__file__).parents[2] / "knowledge" / "catalog-demo"
PROJECT_ID = "00e57f27-4f4c-47d0-be96-84f1b7162a99"
ORG_MANIFEST = 'id: org\nkind: organization\norganization_id: acme\nversion: "1"\n'
PROFILE = """id: java-quarkus-gitlab
name: Perfil org
version: "1"
status: {status}
language: {{ name: java }}
"""


def test_bind_keeps_project_identity_and_returns_profile(tmp_path: Path) -> None:
    catalog = CatalogLoader([DEMO]).load()
    path = config_path(tmp_path)
    path.parent.mkdir()
    path.write_text(json.dumps({"project_id": PROJECT_ID}), encoding=UTF8)

    binding = bind_profile(tmp_path, catalog, JAVA_PROFILE)

    stored = json.loads(path.read_text(encoding=UTF8))
    assert stored["project_id"] == PROJECT_ID
    assert stored[BINDING_KEY] == binding == {PROFILE_ID_KEY: JAVA_PROFILE, "kind": "personal"}
    profile = bound_profile(tmp_path, catalog)
    assert profile is not None
    assert profile.id == JAVA_PROFILE
    # Re-vincular en el mismo ambito es valido.
    assert bind_profile(tmp_path, catalog, "python-uv-mcp")[PROFILE_ID_KEY] == "python-uv-mcp"


def test_unbound_or_foreign_projects_return_nothing(tmp_path: Path, make_catalog) -> None:
    personal = CatalogLoader([DEMO]).load()
    assert bound_profile(tmp_path, personal) is None
    org_root = make_catalog(
        "org",
        files={"profiles/java-quarkus-gitlab.yaml": PROFILE.format(status="approved")},
        manifest=ORG_MANIFEST,
    )
    organization = CatalogLoader([org_root]).load()
    project = tmp_path / "project"
    bind_profile(project, personal, JAVA_PROFILE)
    # Mismo id de perfil, otro ambito: no se sirve el perfil personal a la instancia de trabajo.
    assert bound_profile(project, organization) is None
    with pytest.raises(SdlcError) as raised:
        bind_profile(project, organization, JAVA_PROFILE)
    assert raised.value.code is ErrorCode.CATALOG_REALM_MIXED
    org_project = tmp_path / "org-project"
    assert bind_profile(org_project, organization, JAVA_PROFILE)["organization_id"] == "acme"
    assert bound_profile(org_project, organization) is not None


def test_bind_rejects_missing_or_draft_profiles(tmp_path: Path, make_catalog) -> None:
    root = make_catalog(files={"profiles/java-quarkus-gitlab.yaml": PROFILE.format(status="draft")})
    catalog = CatalogLoader([root]).load()
    for profile_id in (JAVA_PROFILE, "no-existe"):
        with pytest.raises(SdlcError) as raised:
            bind_profile(tmp_path, catalog, profile_id)
        assert raised.value.code is ErrorCode.CATALOG_NOT_FOUND
    assert not config_path(tmp_path).exists()
    empty = CatalogLoader([]).load()
    with pytest.raises(SdlcError):
        bind_profile(tmp_path, empty, JAVA_PROFILE)


@pytest.mark.parametrize("content", ["{no json", "[1, 2]"])
def test_invalid_config_is_rejected(tmp_path: Path, content: str) -> None:
    path = config_path(tmp_path)
    path.parent.mkdir()
    path.write_text(content, encoding=UTF8)
    catalog = CatalogLoader([DEMO]).load()
    with pytest.raises(SdlcError) as raised:
        bind_profile(tmp_path, catalog, JAVA_PROFILE)
    assert raised.value.code is ErrorCode.INVALID_ARGUMENT
    assert str(tmp_path) not in raised.value.message


@pytest.mark.skipif(os.name == "nt", reason="enlaces simbolicos")
def test_bind_refuses_symlinked_state(tmp_path: Path) -> None:
    catalog = CatalogLoader([DEMO]).load()
    outside = tmp_path / "outside"
    outside.mkdir()
    project = tmp_path / "project"
    project.mkdir()
    (project / ".sdlc-manager").symlink_to(outside, target_is_directory=True)
    with pytest.raises(SdlcError) as raised:
        bind_profile(project, catalog, JAVA_PROFILE)
    assert raised.value.code is ErrorCode.INVALID_ARGUMENT
    assert list(outside.iterdir()) == []


@pytest.mark.skipif(os.name == "nt", reason="permisos POSIX")
def test_bind_keeps_file_mode(tmp_path: Path) -> None:
    catalog = CatalogLoader([DEMO]).load()
    bind_profile(tmp_path, catalog, JAVA_PROFILE)
    path = config_path(tmp_path)
    assert stat.S_IMODE(path.stat().st_mode) == 0o644
    path.chmod(0o640)
    bind_profile(tmp_path, catalog, JAVA_PROFILE)
    assert stat.S_IMODE(path.stat().st_mode) == 0o640


def test_bound_profile_ignores_malformed_binding(tmp_path: Path) -> None:
    catalog = CatalogLoader([DEMO]).load()
    path = config_path(tmp_path)
    path.parent.mkdir()
    for binding in ("texto", {"kind": "otro"}, {"kind": "personal", PROFILE_ID_KEY: 3}):
        path.write_text(json.dumps({BINDING_KEY: binding}), encoding=UTF8)
        assert bound_profile(tmp_path, catalog) is None


def test_non_utf8_config_is_rejected_without_rewriting(tmp_path: Path, monkeypatch) -> None:
    path = config_path(tmp_path)
    path.parent.mkdir()
    original = b'{"project_id": "\xff\xfe"}'
    path.write_bytes(original)
    catalog = CatalogLoader([DEMO]).load()
    with pytest.raises(SdlcError) as raised:
        bind_profile(tmp_path, catalog, JAVA_PROFILE)
    assert raised.value.code is ErrorCode.INVALID_ARGUMENT
    assert path.read_bytes() == original

    # Por la CLI: JSON estable de rechazo, sin traza y sin tocar el archivo.
    from sdlc_manager.cli import run_cli
    from sdlc_manager.config import get_settings

    monkeypatch.setenv("SDLC_MANAGER_CATALOG_PATHS", json.dumps([str(DEMO)]))
    get_settings.cache_clear()
    stdout, stderr = io.StringIO(), io.StringIO()
    argv = [BINDING_KEY, "bind", "--project-root", str(tmp_path), "--profile", JAVA_PROFILE]
    try:
        code = run_cli(argv, io.BytesIO(), stdout, stderr)
    finally:
        get_settings.cache_clear()
    result = json.loads(stdout.getvalue())
    assert code == 40
    assert result["error_code"] == "INVALID_ARGUMENT"
    assert "Traceback" not in stderr.getvalue()
    assert path.read_bytes() == original


def write_catalog(root: Path, catalog_id: str, profile: str = JAVA_PROFILE) -> None:
    profiles = root / "catalogs" / "equipo" / "profiles"
    profiles.mkdir(parents=True)
    manifest = "id: " + catalog_id + '\nkind: personal\nversion: "1"\n'
    (profiles.parent / "catalog.yaml").write_text(manifest, encoding=UTF8)
    (profiles / (profile + ".yaml")).write_text(
        PROFILE.format(status="approved").replace("id: " + JAVA_PROFILE, "id: " + profile),
        encoding=UTF8,
    )


def bind_from(cwd: Path, target: Path, monkeypatch, profile: str = JAVA_PROFILE):
    from sdlc_manager.cli import run_cli
    from sdlc_manager.config import get_settings

    monkeypatch.chdir(cwd)
    monkeypatch.setenv("SDLC_MANAGER_CATALOG_PATHS", '["project:catalogs/equipo"]')
    get_settings.cache_clear()
    stdout = io.StringIO()
    argv = ["catalog", "bind", "--project-root", str(target), "--profile", profile]
    try:
        code = run_cli(argv, io.BytesIO(), stdout, io.StringIO())
    finally:
        get_settings.cache_clear()
    return code, json.loads(stdout.getvalue())


def test_bind_resolves_project_catalog_against_target_project(tmp_path: Path, monkeypatch) -> None:
    a = tmp_path / "a"
    b = tmp_path / "b"
    a.mkdir()
    b.mkdir()
    write_catalog(b, "catalogo-b")
    code, result = bind_from(a, b, monkeypatch)
    assert code == 0
    assert result["binding"]["profile_id"] == JAVA_PROFILE
    assert config_path(b).is_file()
    assert not config_path(a).exists()


def test_bind_does_not_use_a_homonym_catalog_of_the_caller(tmp_path: Path, monkeypatch) -> None:
    import shutil

    a = tmp_path / "a"
    b = tmp_path / "b"
    a.mkdir()
    b.mkdir()
    write_catalog(a, "catalogo-a", "perfil-a")
    write_catalog(b, "catalogo-b", "perfil-b")
    # El perfil de B existe solo en B: si se cargara el catalogo de A, fallaria.
    code, result = bind_from(a, b, monkeypatch, "perfil-b")
    assert code == 0
    saved = json.loads(config_path(b).read_text(encoding=UTF8))[BINDING_KEY]
    assert saved[PROFILE_ID_KEY] == "perfil-b"
    # El perfil de A no existe en el catalogo de B.
    config_path(b).unlink()
    code, result = bind_from(a, b, monkeypatch, "perfil-a")
    assert code == 40
    assert result["error_code"] == "CATALOG_NOT_FOUND"
    assert not config_path(b).exists()

    # Si B no tiene el catalogo, el de A no lo sustituye.
    shutil.rmtree(b / "catalogs")
    code, result = bind_from(a, b, monkeypatch)
    assert code == 40
    assert result["error_code"] == "CATALOG_INVALID"
    assert not config_path(b).exists()
