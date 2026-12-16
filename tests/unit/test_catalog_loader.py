"""SPEC-013: validacion, limites y aislamiento del catalogo (contenido ficticio)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from sdlc_manager.domain.catalog import InclusionMode, ItemStatus, RealmKind
from sdlc_manager.domain.errors import ErrorCode
from sdlc_manager.infrastructure.catalog.loader import (
    MAX_FILE_BYTES,
    CatalogLoader,
    CatalogLoadError,
    CatalogRealmMixedError,
)

PROFILE_PATH = "profiles/demo-profile.yaml"
STEERING_PATH = "steerings/demo-steering.md"
SKILL_PATH = "skills/demo-skill/SKILL.md"
ALWAYS = "inclusion: always"
SKILL_NAME = "demo-skill"
EMPTY = ""
ID_FIELD = "id"
STATUS_FIELD = "status"
PROFILE_ID = "demo-profile"
JAVA_PROFILE = "java-quarkus-gitlab"
INVALID_YAML = "INVALID_YAML"
INVALID_FIELD = "INVALID_FIELD"
UNKNOWN_FIELD = "UNKNOWN_FIELD"
SKILL_DESCRIPTION = "Skill de prueba."
PROFILES = "profiles"
MANIFEST = "catalog.yaml"
ORG_DIR = "org"
STEERINGS = "steerings"
SKILL_DIR = "skill"
SKILLS = "skills"
OUTSIDE_ROOT = "OUTSIDE_ROOT"
SYMLINKS_REASON = "enlaces simbolicos"
UNREADABLE = "UNREADABLE"
DEMO = Path(__file__).parents[2] / "knowledge" / "catalog-demo"
ORG_MANIFEST = 'id: org-a\nkind: organization\norganization_id: acme\nversion: "1"\n'
PROFILE = """id: demo-profile
name: Perfil demo
version: "1.0.0"
status: approved
language: { name: python, version: "3.12" }
"""
STEERING = """---
id: demo-steering
title: Demo
version: "1.0.0"
status: approved
inclusion: always
---
Cuerpo.
"""
SKILL = """---
name: demo-skill
description: Skill de prueba.
---
Pasos del skill.
"""


def load_errors(*roots: Path) -> list[tuple[str, str, str | None]]:
    loader = CatalogLoader(list(roots))
    with pytest.raises(CatalogLoadError) as raised:
        loader.load()
    assert raised.value.code is ErrorCode.CATALOG_INVALID
    return [(item.code, item.path, item.field) for item in raised.value.errors]


def test_demo_catalog_loads_with_all_pieces() -> None:
    catalog = CatalogLoader([DEMO]).load()

    assert catalog.realm is not None
    assert catalog.realm.kind is RealmKind.PERSONAL
    assert catalog.catalog_ids == ("demo-personal",)
    assert set(catalog.profiles) == {JAVA_PROFILE, "python-uv-mcp"}
    profile = catalog.profiles[JAVA_PROFILE]
    assert profile.language.version == "21"
    assert profile.frameworks == ("quarkus", "hibernate-orm-panache")
    assert profile.avoid == ("Evitar inyección por campo.",)
    steering = catalog.steerings["quarkus-rest-conventions"]
    assert steering.inclusion is InclusionMode.FILE_MATCH
    assert steering.file_match_pattern == ("**/*Resource.java",)
    assert steering.body.startswith("- Devolver")
    assert catalog.steerings["experimental-idea"].status is ItemStatus.DRAFT
    assert "experimental-idea" not in {item.id for item in catalog.approved_steerings()}
    skill = catalog.skills["code-review"]
    assert skill.has_scripts is False
    assert skill.status is ItemStatus.APPROVED


def test_no_roots_means_empty_catalog() -> None:
    catalog = CatalogLoader([]).load()
    assert catalog.realm is None
    assert catalog.approved_profiles() == []


def test_valid_custom_catalog_with_scripts_and_single_pattern(make_catalog) -> None:
    root = make_catalog(
        files={
            PROFILE_PATH: PROFILE,
            STEERING_PATH: STEERING.replace(
                ALWAYS, 'inclusion: fileMatch\nfileMatchPattern: "*.py"'
            ),
            SKILL_PATH: SKILL,
            "skills/demo-skill/scripts/run.sh": "echo nunca se ejecuta\n",
            "profiles/README.txt": "se ignora",
        }
    )
    catalog = CatalogLoader([root]).load()
    assert catalog.steerings["demo-steering"].file_match_pattern == ("*.py",)
    assert catalog.skills[SKILL_NAME].has_scripts is True
    assert catalog.approved_profile(PROFILE_ID) is not None
    assert catalog.approved_steering("missing") is None


@pytest.mark.parametrize(
    ("relative", "content", "expected"),
    [
        (
            STEERING_PATH,
            STEERING.replace(ALWAYS, "inclusion: auto\nname: demo"),
            (INVALID_FIELD, STEERING_PATH, None),
        ),
        (
            STEERING_PATH,
            STEERING.replace(ALWAYS, "inclusion: fileMatch"),
            (INVALID_FIELD, STEERING_PATH, None),
        ),
        (
            STEERING_PATH,
            "Sin front matter\n",
            ("FRONT_MATTER_MISSING", STEERING_PATH, None),
        ),
        (
            STEERING_PATH,
            "---\nid: demo-steering\n",
            ("FRONT_MATTER_UNTERMINATED", STEERING_PATH, None),
        ),
        (
            STEERING_PATH,
            "---\n- a\n- b\n---\ncuerpo\n",
            (INVALID_YAML, STEERING_PATH, None),
        ),
        (
            STEERING_PATH,
            STEERING.replace("status: approved", "status: approved\nbody: inyectado"),
            (UNKNOWN_FIELD, STEERING_PATH, "body"),
        ),
        (
            STEERING_PATH,
            STEERING.replace("status: approved", "status: approved\nowner: alguien"),
            (UNKNOWN_FIELD, STEERING_PATH, "owner"),
        ),
        (
            "steerings/other-name.md",
            STEERING,
            ("NAME_MISMATCH", "steerings/other-name.md", ID_FIELD),
        ),
        (
            "profiles/Bad_Id.yaml",
            PROFILE.replace("id: demo-profile", "id: Bad_Id"),
            ("INVALID_ID", "profiles/Bad_Id.yaml", ID_FIELD),
        ),
        (
            PROFILE_PATH,
            PROFILE.replace('version: "1.0.0"', "version: 1.0"),
            (INVALID_FIELD, PROFILE_PATH, "version"),
        ),
        (
            PROFILE_PATH,
            "id: [abierto\n",
            (INVALID_YAML, PROFILE_PATH, None),
        ),
        (
            SKILL_PATH,
            "---\ndescription: Sin nombre.\n---\nPasos\n",
            ("MISSING_FIELD", SKILL_PATH, "name"),
        ),
        (
            SKILL_PATH,
            "---\nname: demo-skill\n---\nPasos\n",
            ("MISSING_FIELD", SKILL_PATH, "description"),
        ),
        (
            SKILL_PATH,
            SKILL.replace("name: demo-skill", "name: otro"),
            ("NAME_MISMATCH", SKILL_PATH, "name"),
        ),
        (
            SKILL_PATH,
            SKILL.replace("name: demo-skill", "name: demo--skill"),
            ("INVALID_ID", SKILL_PATH, "name"),
        ),
        (
            SKILL_PATH,
            SKILL.replace(SKILL_DESCRIPTION, "x" * 1025),
            (INVALID_FIELD, SKILL_PATH, "description"),
        ),
        (
            SKILL_PATH,
            SKILL.replace(SKILL_DESCRIPTION, "Demo.\nmetadata: { status: maybe }"),
            (INVALID_FIELD, SKILL_PATH, None),
        ),
        (
            SKILL_PATH,
            SKILL.replace(SKILL_DESCRIPTION, "Demo.\napplies_to: { phases: [dev] }"),
            (UNKNOWN_FIELD, SKILL_PATH, "applies_to"),
        ),
        (
            "skills/demo-skill/README.md",
            "sin SKILL.md",
            ("FILE_MISSING", SKILL_PATH, None),
        ),
    ],
)
def test_invalid_files_are_reported_per_file(make_catalog, relative, content, expected) -> None:
    root = make_catalog(files={relative: content})
    assert expected in load_errors(root)


def test_auto_steering_requires_description_with_reason(make_catalog) -> None:
    root = make_catalog(
        files={STEERING_PATH: STEERING.replace(ALWAYS, "inclusion: auto\nname: demo")}
    )
    loader = CatalogLoader([root])
    with pytest.raises(CatalogLoadError) as raised:
        loader.load()
    assert "auto exige name y description" in (raised.value.errors[0].detail or "")


def test_oversized_and_non_utf8_files_are_rejected(make_catalog) -> None:
    root = make_catalog(files={"steerings/big.md": STEERING + "x" * MAX_FILE_BYTES})
    (root / PROFILES).mkdir()
    (root / PROFILES / "latin.yaml").write_bytes("name: \xe1rbol\n".encode("latin-1"))
    errors = load_errors(root)
    assert ("FILE_TOO_LARGE", "steerings/big.md", None) in errors
    assert ("INVALID_ENCODING", "profiles/latin.yaml", None) in errors


def test_manifest_is_mandatory_and_realm_rules_apply(make_catalog) -> None:
    missing = make_catalog("missing", manifest=None)
    org_without_id = make_catalog(ORG_DIR, manifest='id: org\nkind: organization\nversion: "1"\n')
    personal_with_org = make_catalog(
        "personal", manifest='id: p\nkind: personal\norganization_id: acme\nversion: "1"\n'
    )
    assert load_errors(missing) == [("FILE_MISSING", MANIFEST, None)]
    assert (INVALID_FIELD, MANIFEST, None) in load_errors(org_without_id)
    assert (INVALID_FIELD, MANIFEST, None) in load_errors(personal_with_org)


def test_manifest_directory_is_not_a_file(make_catalog) -> None:
    root = make_catalog(manifest=None)
    (root / MANIFEST).mkdir()
    assert load_errors(root) == [("NOT_A_FILE", MANIFEST, None)]


def test_missing_root_is_reported_without_absolute_path(tmp_path: Path) -> None:
    loader = CatalogLoader([tmp_path / "no-existe"])
    with pytest.raises(CatalogLoadError) as raised:
        loader.load()
    assert raised.value.errors[0].as_dict() == {
        "code": "ROOT_NOT_FOUND",
        "root": 1,
        "path": ".",
        "field": None,
        "detail": None,
    }
    assert str(tmp_path) not in raised.value.message


@pytest.mark.parametrize(
    "second_manifest",
    [ORG_MANIFEST, ORG_MANIFEST.replace("acme", "other").replace("org-a", "org-b")],
)
def test_mixed_realms_never_load(make_catalog, second_manifest) -> None:
    first = make_catalog(
        "first", manifest=ORG_MANIFEST.replace("org-a", "org-0").replace("acme", "globex")
    )
    second = make_catalog("second", manifest=second_manifest)
    loader = CatalogLoader([first, second])
    with pytest.raises(CatalogRealmMixedError) as raised:
        loader.load()
    assert raised.value.code is ErrorCode.CATALOG_REALM_MIXED


def test_personal_and_organization_roots_are_mixed(make_catalog) -> None:
    loader = CatalogLoader([make_catalog("p"), make_catalog("o", manifest=ORG_MANIFEST)])
    with pytest.raises(CatalogRealmMixedError):
        loader.load()


def test_same_realm_roots_merge_and_reject_duplicates(make_catalog) -> None:
    first = make_catalog("a", files={PROFILE_PATH: PROFILE})
    second = make_catalog(
        "b",
        files={
            STEERING_PATH: STEERING,
            SKILL_PATH: SKILL,
        },
    )
    catalog = CatalogLoader([first, second]).load()
    assert set(catalog.profiles) == {PROFILE_ID}
    assert set(catalog.skills) == {SKILL_NAME}

    duplicate = make_catalog("c", files={PROFILE_PATH: PROFILE})
    assert load_errors(first, duplicate) == [("DUPLICATE_ID", PROFILE_PATH, None)]


@pytest.mark.skipif(os.name == "nt", reason=SYMLINKS_REASON)
def test_symlinks_escaping_the_root_are_rejected(make_catalog, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    (outside / STEERINGS).mkdir(parents=True)
    (outside / "secret.md").write_text(STEERING, encoding="utf-8")
    (outside / SKILL_DIR).mkdir()
    (outside / SKILL_DIR / "SKILL.md").write_text(SKILL, encoding="utf-8")
    root = make_catalog()
    (root / STEERINGS).mkdir()
    (root / STEERINGS / "demo-steering.md").symlink_to(outside / "secret.md")
    (root / SKILLS).mkdir()
    (root / SKILLS / SKILL_NAME).symlink_to(outside / SKILL_DIR, target_is_directory=True)
    (root / PROFILES).symlink_to(outside / STEERINGS, target_is_directory=True)

    errors = load_errors(root)

    assert (OUTSIDE_ROOT, STEERING_PATH, None) in errors
    assert (OUTSIDE_ROOT, SKILL_PATH, None) in errors
    assert (OUTSIDE_ROOT, PROFILES, None) in errors


@pytest.mark.skipif(os.name == "nt", reason=SYMLINKS_REASON)
def test_symlinked_skills_dir_and_directory_entries(make_catalog, tmp_path: Path) -> None:
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    root = make_catalog(files={"steerings/nested.md/keep": "x"})
    (root / SKILLS).symlink_to(outside, target_is_directory=True)
    (root / STEERINGS / "inner.md").symlink_to(root / MANIFEST)
    errors = load_errors(root)
    assert (OUTSIDE_ROOT, SKILLS, None) in errors
    # Un enlace interno es valido como lectura, pero no es un steering valido.
    assert ("FRONT_MATTER_MISSING", "steerings/inner.md", None) in errors
    assert not any(path.startswith("steerings/nested.md") for _, path, _ in errors)


@pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="permisos POSIX")
def test_unreadable_files_and_symlink_loops_are_reported(make_catalog) -> None:
    root = make_catalog(files={PROFILE_PATH: PROFILE})
    (root / PROFILE_PATH).chmod(0)
    (root / STEERINGS).mkdir()
    (root / STEERINGS / "loop.md").symlink_to(root / STEERINGS / "loop.md")
    try:
        errors = load_errors(root)
    finally:
        (root / PROFILE_PATH).chmod(0o644)
    assert (UNREADABLE, PROFILE_PATH, None) in errors
    assert (UNREADABLE, "steerings/loop.md", None) in errors


@pytest.mark.skipif(os.name == "nt", reason=SYMLINKS_REASON)
def test_root_symlink_loop_is_not_found(tmp_path: Path) -> None:
    loop = tmp_path / "loop"
    loop.symlink_to(loop)
    assert load_errors(loop) == [("ROOT_NOT_FOUND", ".", None)]


@pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="permisos POSIX")
def test_unlistable_directory_is_reported(make_catalog) -> None:
    root = make_catalog(files={PROFILE_PATH: PROFILE})
    (root / PROFILES).chmod(0)
    try:
        errors = load_errors(root)
    finally:
        (root / PROFILES).chmod(0o755)
    assert errors == [(UNREADABLE, PROFILES, None)]


def test_malformed_directories_are_reported(make_catalog) -> None:
    root = make_catalog(
        files={PROFILES: "no es carpeta", "skills/loose.md": "x", "skills/.keep": ""}
    )
    errors = load_errors(root)
    assert ("NOT_A_DIRECTORY", PROFILES, None) in errors
    assert ("NOT_A_DIRECTORY", "skills/loose.md", None) in errors
    assert not any(path == "skills/.keep" for _, path, _ in errors)


def test_draft_skill_is_loaded_but_not_approved(make_catalog) -> None:
    root = make_catalog(
        files={
            SKILL_PATH: SKILL.replace(
                SKILL_DESCRIPTION, "Demo.\nmetadata: { status: draft }\nlicense: MIT"
            )
        }
    )
    catalog = CatalogLoader([root]).load()
    assert catalog.skills[SKILL_NAME].status is ItemStatus.DRAFT
    assert catalog.approved_skills() == []


def test_error_message_is_truncated(make_catalog) -> None:
    files = {f"steerings/s{index}.md": "sin front matter" for index in range(12)}
    loader = CatalogLoader([make_catalog(files=files)])
    with pytest.raises(CatalogLoadError) as raised:
        loader.load()
    assert len(raised.value.errors) == 12
    assert raised.value.message.endswith("y 2 error(es) mas")


# Revision de Jorge: dos fases, claves duplicadas, glob e inmutabilidad -----------------

BROKEN_CONTENT = {
    PROFILE_PATH: "id: x\n",
    STEERING_PATH: "sin front matter",
    SKILL_PATH: "---\nname: otro\n---\n",
}


def spy_file_access(monkeypatch) -> list[str]:
    """Registra, en orden, cada archivo abierto y cada carpeta listada."""
    events: list[str] = []
    original_open, original_iterdir = Path.open, Path.iterdir

    def spy_open(self: Path, *args: object, **kwargs: object):
        events.append(self.name)
        return original_open(self, *args, **kwargs)

    def spy_iterdir(self: Path):
        events.append(self.name + "/")
        return original_iterdir(self)

    monkeypatch.setattr(Path, "open", spy_open)
    monkeypatch.setattr(Path, "iterdir", spy_iterdir)
    return events


def test_realm_mix_wins_over_invalid_content_without_opening_it(make_catalog, monkeypatch) -> None:
    personal = make_catalog("personal", BROKEN_CONTENT)
    organization = make_catalog(ORG_DIR, BROKEN_CONTENT, manifest=ORG_MANIFEST)
    loader = CatalogLoader([personal, organization])
    events = spy_file_access(monkeypatch)
    with pytest.raises(CatalogRealmMixedError):
        loader.load()
    assert events == [MANIFEST, MANIFEST]


def test_invalid_manifest_stops_before_content(make_catalog, monkeypatch) -> None:
    valid = make_catalog("valid", BROKEN_CONTENT)
    invalid = make_catalog("invalid", BROKEN_CONTENT, manifest="id: X\n")
    loader = CatalogLoader([valid, invalid])
    events = spy_file_access(monkeypatch)
    errors = load_errors_with(loader)
    assert {path for _, path, _ in errors} == {MANIFEST}
    assert events == [MANIFEST, MANIFEST]


def test_every_manifest_is_read_before_any_content(make_catalog, monkeypatch) -> None:
    first = make_catalog("first", {PROFILE_PATH: PROFILE})
    second = make_catalog("second", {SKILL_PATH: SKILL})
    loader = CatalogLoader([first, second])
    events = spy_file_access(monkeypatch)
    catalog = loader.load()
    assert set(catalog.profiles) == {PROFILE_ID}
    assert events[:2] == [MANIFEST, MANIFEST]
    assert MANIFEST not in events[2:]
    assert loader.load_realm() == catalog.realm


def test_load_realm_reads_only_manifests(make_catalog, monkeypatch) -> None:
    root = make_catalog(ORG_DIR, BROKEN_CONTENT, manifest=ORG_MANIFEST)
    loader = CatalogLoader([root])
    events = spy_file_access(monkeypatch)
    realm = loader.load_realm()
    assert realm is not None
    assert realm.identity == "organization/acme"
    assert events == [MANIFEST]
    assert CatalogLoader([]).load_realm() is None


def load_errors_with(loader: CatalogLoader) -> list[tuple[str, str, str | None]]:
    with pytest.raises(CatalogLoadError) as raised:
        loader.load()
    return [(item.code, item.path, item.field) for item in raised.value.errors]


@pytest.mark.parametrize(
    ("relative", "content", "field"),
    [
        (MANIFEST, 'id: a\nid: b\nkind: personal\nversion: "1"\n', ID_FIELD),
        (PROFILE_PATH, PROFILE + "status: draft\n", STATUS_FIELD),
        (
            SKILL_PATH,
            SKILL.replace(
                SKILL_DESCRIPTION,
                SKILL_DESCRIPTION + "\nmetadata:\n  status: draft\n  status: approved",
            ),
            "metadata.status",
        ),
        (
            STEERING_PATH,
            STEERING.replace(ALWAYS, "inclusion: always\napplies_to:\n  - {a: 1, a: 2}"),
            "applies_to[0].a",
        ),
    ],
)
def test_duplicate_yaml_keys_are_rejected_with_file_and_field(
    make_catalog, relative: str, content: str, field: str
) -> None:
    if relative == MANIFEST:
        root = make_catalog(manifest=content)
    else:
        root = make_catalog(files={relative: content})
    assert load_errors(root) == [("DUPLICATE_KEY", relative, field)]


def test_yaml_aliases_and_merge_keys_are_still_valid(make_catalog) -> None:
    root = make_catalog(files={PROFILE_PATH: PROFILE + "frameworks: &fw [quarkus]\ntesting: *fw\n"})
    catalog = CatalogLoader([root]).load()
    assert catalog.profiles[PROFILE_ID].testing == ("quarkus",)


def test_glob_budget_is_enforced_while_loading(make_catalog) -> None:
    pattern = "{a,b}" * 7
    root = make_catalog(
        files={
            STEERING_PATH: STEERING.replace(
                ALWAYS, f'inclusion: fileMatch\nfileMatchPattern: "{pattern}"'
            )
        }
    )
    assert load_errors(root) == [("INVALID_PATTERN", STEERING_PATH, "fileMatchPattern")]


def test_published_catalog_is_deeply_immutable() -> None:
    catalog = CatalogLoader([DEMO]).load()
    profile = catalog.profiles[JAVA_PROFILE]
    skill = catalog.skills["code-review"]
    with pytest.raises(TypeError):
        catalog.profiles["otro"] = profile  # type: ignore[index]
    with pytest.raises(TypeError):
        skill.metadata["status"] = "draft"  # type: ignore[index]
    with pytest.raises(AttributeError):
        profile.frameworks.append("spring")  # type: ignore[attr-defined]
    with pytest.raises(ValueError, match="frozen"):
        profile.name = "otro"
    steering = catalog.steerings["quarkus-rest-conventions"]
    assert isinstance(steering.applies_to.profiles, tuple)
    assert isinstance(steering.tags, tuple)
    assert skill.model_dump()["metadata"] == {STATUS_FIELD: "approved"}


def test_catalog_copies_the_indexes_it_receives() -> None:
    source = CatalogLoader([DEMO]).load()
    profiles = dict(source.profiles)
    copy = type(source)(realm=source.realm, profiles=profiles)
    profiles.clear()
    assert set(copy.profiles) == set(source.profiles)


def test_empty_yaml_file_is_not_an_object(make_catalog) -> None:
    root = make_catalog(files={PROFILE_PATH: EMPTY})
    assert load_errors(root) == [(INVALID_YAML, PROFILE_PATH, None)]


def test_two_merge_keys_in_one_mapping_are_rejected(make_catalog) -> None:
    manifest = (
        "base1: &b1 {id: primero}\nbase2: &b2 {id: segundo}\n<<: *b1\n<<: *b2\n"
        'kind: personal\nversion: "1"\n'
    )
    root = make_catalog(manifest=manifest)
    assert load_errors(root) == [("DUPLICATE_KEY", MANIFEST, "<<")]


def test_single_merge_key_still_works(make_catalog) -> None:
    skill = SKILL.replace(
        SKILL_DESCRIPTION,
        SKILL_DESCRIPTION + "\nmetadata:\n  <<: {status: approved}",
    )
    root = make_catalog(files={SKILL_PATH: skill})
    assert CatalogLoader([root]).load().skills[SKILL_NAME].status is ItemStatus.APPROVED
