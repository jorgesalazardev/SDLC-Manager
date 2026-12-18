"""Exportacion nativa contra el sistema de archivos (SPEC-015).

Cubre idempotencia, conflicto, estado por huella, retiro que restaura, aislamiento por
ambito (D-08, REALM_MISMATCH), solo aprobados (D-33) y confinamiento de rutas.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from sdlc_manager.config import Settings
from sdlc_manager.domain.catalog import Realm, RealmKind
from sdlc_manager.domain.errors import ErrorCode, SdlcError
from sdlc_manager.infrastructure.catalog.binding import bind_profile
from sdlc_manager.infrastructure.catalog.loader import CatalogLoader
from sdlc_manager.infrastructure.export.exporter import Destination, NativeExporter
from sdlc_manager.infrastructure.export.model import (
    ExportClient,
    ExportItem,
    ExportOptions,
    ExportPlan,
    ExportTarget,
    FileMode,
    ItemKind,
)
from sdlc_manager.infrastructure.export.primitives import (
    BLOCK_END,
    BLOCK_START,
    HOOK_MARKER,
    fingerprint,
)
from sdlc_manager.infrastructure.export.service import ExportRequest, ExportService

FILES = "files"
KIRO_DIR = ".kiro"
STATUS = "status"
SUMMARY = "summary"
UNCHANGED = "unchanged"
BACKUPS = "backups"
UTF8 = "utf-8"
STATE_DIR = ".sdlc-manager"
KIRO_PREFIX = "~/.kiro/"
HOOKS_FIELD = "hooks"
AGENTS_DISPLAY = "./AGENTS.md"
AGENTS_DIR = ".agents"

AGENTS = "AGENTS.md"
HOOKS = ".codex/hooks.json"
TEAM = "steering/team-always.md"
REVIEW = "skills/review/SKILL.md"
KIRO_MANIFEST = ".sdlc-manager/exports/kiro.json"
USER_AGENTS = "# Mi proyecto\n\nInstrucciones propias.\n"
CONFLICT = ErrorCode.EXPORT_CONFLICT
TEAM_STEERING = "steerings/team-always.md"
CODEX_MANIFEST = ".sdlc-manager/exports/codex.json"
ACTION = "action"
REASON = "reason"
UPDATE_ACTION = "update"
CONFLICT_ACTION = "conflict"
STEERING_DIR = "steering"
CODEX_DIR = ".codex"
USER_SKILL_TEXT = "skill propio"
ORGANIZATION_MANIFEST = (
    'id: test-org\nkind: organization\norganization_id: acme\nversion: "1.0.0"\n'
)


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = tmp_path / "proyecto"
    root.mkdir()
    return root


def _service(root: Path, home: Path, environ: dict[str, str] | None = None) -> ExportService:
    return ExportService(CatalogLoader([root]).load(), environ or {}, home)


def _request(client: ExportClient, target: ExportTarget, project: Path, **extra) -> ExportRequest:
    return ExportRequest(client=client, target=target, project_root=project, **extra)


def _kiro_global(project: Path, **extra) -> ExportRequest:
    extra.setdefault("confirm_realm", "personal")
    return _request(ExportClient.KIRO, ExportTarget.GLOBAL, project, **extra)


def _codex(project: Path, **extra) -> ExportRequest:
    return _request(ExportClient.CODEX, ExportTarget.WORKSPACE, project, **extra)


def _actions(report: dict) -> dict[str, str]:
    return {item["path"]: item[ACTION] for item in report[FILES]}


def _states(report: dict) -> dict[str, str]:
    return {item["path"]: item["state"] for item in report[FILES]}


def _snapshot(root: Path) -> dict[str, bytes]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def _code(error: pytest.ExceptionInfo[SdlcError]) -> ErrorCode:
    return error.value.code


def test_kiro_global_apply_is_idempotent_and_reversible(
    export_catalog, project: Path, isolated_user_dirs: Path
) -> None:
    service = _service(export_catalog(), isolated_user_dirs)
    kiro = isolated_user_dirs / KIRO_DIR
    planned = service.plan(_kiro_global(project))
    assert planned[STATUS] == "planned"
    assert planned["destination"] == "~/.kiro"
    assert not kiro.exists()
    applied = service.apply(_kiro_global(project))
    assert applied[SUMMARY] == {"create": 5}
    assert applied["validation"].startswith("PENDIENTE")
    first = _snapshot(kiro)
    assert set(first) >= {TEAM, REVIEW, KIRO_MANIFEST}
    again = service.apply(_kiro_global(project))
    assert again[SUMMARY] == {UNCHANGED: 5}
    assert again[BACKUPS] == []
    assert _snapshot(kiro) == first
    manifest = json.loads((kiro / KIRO_MANIFEST).read_text(encoding=UTF8))
    assert manifest["realm"] == "personal"
    assert all(not key.startswith("/") for key in manifest[FILES])
    assert str(isolated_user_dirs) not in json.dumps(applied)
    removed = service.remove(_kiro_global(project))
    assert removed[SUMMARY] == {"remove": 5}
    assert len(removed[BACKUPS]) == 5
    assert sorted(path.name for path in kiro.iterdir()) == [STATE_DIR]
    assert not (kiro / KIRO_MANIFEST).exists()
    assert service.remove(_kiro_global(project))[STATUS] == "not_exported"


def test_status_detects_pending_outdated_missing_stale_and_modified(
    export_catalog, project: Path, isolated_user_dirs: Path
) -> None:
    root = export_catalog()
    kiro = isolated_user_dirs / KIRO_DIR
    pending = _service(root, isolated_user_dirs).status(_kiro_global(project))
    assert set(_states(pending).values()) == {"pending"}
    _service(root, isolated_user_dirs).apply(_kiro_global(project))
    changed = export_catalog(
        overrides={
            TEAM_STEERING: (
                '---\nid: team-always\ntitle: Reglas\nversion: "2"\nstatus: approved\n'
                "inclusion: always\n---\nNUEVA\n"
            ),
            "steerings/notes-manual.md": (
                '---\nid: notes-manual\ntitle: Notas\nversion: "2"\nstatus: draft\n'
                "inclusion: manual\n---\nx\n"
            ),
        }
    )
    (kiro / REVIEW).unlink()
    status = _service(changed, isolated_user_dirs).status(_kiro_global(project))
    states = _states(status)
    assert states[KIRO_PREFIX + TEAM] == "outdated"
    assert states[KIRO_PREFIX + REVIEW] == "missing"
    assert states["~/.kiro/steering/notes-manual.md"] == "stale"
    assert states["~/.kiro/steering/sec-auto.md"] == "in_sync"
    applied = _service(changed, isolated_user_dirs).apply(_kiro_global(project))
    assert applied[SUMMARY] == {"create": 1, "remove": 1, UNCHANGED: 2, UPDATE_ACTION: 1}
    # D-33: un steering que deja de estar aprobado se retira del destino.
    assert not (kiro / STEERING_DIR / "notes-manual.md").exists()
    assert "NUEVA" in (kiro / TEAM).read_text(encoding=UTF8)
    (kiro / TEAM).write_text("editado a mano", encoding=UTF8)
    modified = _service(changed, isolated_user_dirs).status(_kiro_global(project))
    assert _states(modified)[KIRO_PREFIX + TEAM] == "modified"


def test_apply_with_conflict_writes_nothing(
    export_catalog, project: Path, isolated_user_dirs: Path
) -> None:
    service = _service(export_catalog(), isolated_user_dirs)
    kiro = isolated_user_dirs / KIRO_DIR
    (kiro / STEERING_DIR).mkdir(parents=True)
    (kiro / TEAM).write_text("archivo propio del usuario", encoding=UTF8)
    before = _snapshot(kiro)
    request = _kiro_global(project)
    with pytest.raises(SdlcError) as error:
        service.apply(request)
    assert _code(error) is CONFLICT
    assert "UNMANAGED" in error.value.message
    assert _snapshot(kiro) == before
    dry = service.apply(_kiro_global(project, dry_run=True))
    assert dry[STATUS] == "planned"
    assert _actions(dry)[KIRO_PREFIX + TEAM] == CONFLICT_ACTION


def test_identical_unmanaged_file_is_adopted(
    export_catalog, project: Path, isolated_user_dirs: Path
) -> None:
    service = _service(export_catalog(), isolated_user_dirs)
    global_request = _kiro_global(project)
    service.apply(global_request)
    kiro = isolated_user_dirs / KIRO_DIR
    # Simula un artefacto identico preexistente, sin borrar ningun manifiesto.
    content = (kiro / REVIEW).read_bytes()
    service.remove(global_request)
    (kiro / REVIEW).parent.mkdir(parents=True)
    (kiro / REVIEW).write_bytes(content)
    adopted = service.apply(global_request)
    assert adopted[SUMMARY][UNCHANGED] == 1
    service.remove(global_request)
    assert (kiro / REVIEW).read_bytes() == content


def test_codex_preserves_user_content_and_remove_restores(
    export_catalog, project: Path, isolated_user_dirs: Path
) -> None:
    root = export_catalog()
    bind_profile(project, CatalogLoader([root]).load(), "java-api")
    (project / AGENTS).write_text(USER_AGENTS, encoding=UTF8)
    foreign = {
        HOOKS_FIELD: {"SessionStart": [{HOOKS_FIELD: [{"type": "command", "command": "propio"}]}]}
    }
    (project / CODEX_DIR).mkdir()
    (project / HOOKS).write_text(json.dumps(foreign), encoding=UTF8)
    before = _snapshot(project)
    service = _service(root, isolated_user_dirs)
    applied = service.apply(_codex(project))
    assert _actions(applied)[AGENTS_DISPLAY] == UPDATE_ACTION
    agents = (project / AGENTS).read_text(encoding=UTF8)
    assert agents.startswith(USER_AGENTS.rstrip("\n"))
    assert "MARCA-PERFIL-PREFIERE" in agents
    hooks = json.loads((project / HOOKS).read_text(encoding=UTF8))
    assert len(hooks[HOOKS_FIELD]["SessionStart"]) == 2
    assert HOOK_MARKER in json.dumps(hooks)
    assert service.apply(_codex(project))[SUMMARY] == {UNCHANGED: 6}
    removed = service.remove(_codex(project))
    assert removed[STATUS] == "removed"
    after = _snapshot(project)
    assert after[AGENTS] == before[AGENTS]
    assert json.loads(after[HOOKS]) == foreign
    assert not (project / AGENTS_DIR).exists()


def test_codex_created_files_are_deleted_on_remove(
    export_catalog, project: Path, isolated_user_dirs: Path
) -> None:
    service = _service(export_catalog(), isolated_user_dirs)
    service.apply(_codex(project))
    assert (project / AGENTS).is_file()
    service.remove(_codex(project, dry_run=True))
    assert (project / AGENTS).is_file()
    service.remove(_codex(project))
    assert not (project / AGENTS).exists()
    assert not (project / CODEX_DIR).exists()


def test_block_in_preexisting_empty_file_is_kept_empty(
    export_catalog, project: Path, isolated_user_dirs: Path
) -> None:
    (project / AGENTS).write_text("", encoding=UTF8)
    service = _service(export_catalog(), isolated_user_dirs)
    service.apply(_codex(project, options=ExportOptions(hooks=False)))
    service.remove(_codex(project))
    assert (project / AGENTS).read_text(encoding=UTF8) == ""


def test_broken_markers_and_edited_block_are_conflicts(
    export_catalog, project: Path, isolated_user_dirs: Path
) -> None:
    service = _service(export_catalog(), isolated_user_dirs)
    (project / AGENTS).write_text(f"{BLOCK_START}\nsin fin\n", encoding=UTF8)
    report = service.plan(_codex(project))
    assert next(item for item in report[FILES] if item["path"] == AGENTS_DISPLAY)[REASON] == (
        "INVALID_MANAGED"
    )
    (project / AGENTS).write_text(USER_AGENTS, encoding=UTF8)
    service.apply(_codex(project))
    text = (project / AGENTS).read_text(encoding=UTF8)
    (project / AGENTS).write_text(text.replace("MARCA-TEAM-ALWAYS", "otra cosa"), encoding=UTF8)
    request = _codex(project)
    with pytest.raises(SdlcError) as error:
        service.remove(request)
    assert _code(error) is CONFLICT
    assert "MODIFIED" in error.value.message
    (project / AGENTS).write_text(f"{BLOCK_END}\n", encoding=UTF8)
    request = _codex(project)
    with pytest.raises(SdlcError) as broken:
        service.remove(request)
    assert "INVALID_MANAGED" in broken.value.message


def test_codex_agents_size_limit(export_catalog, project: Path, isolated_user_dirs: Path) -> None:
    (project / AGENTS).write_text("x" * (32 * 1024), encoding=UTF8)
    report = _service(export_catalog(), isolated_user_dirs).plan(_codex(project))
    item = next(entry for entry in report[FILES] if entry["path"] == AGENTS_DISPLAY)
    assert (item[ACTION], item[REASON]) == (CONFLICT_ACTION, "TOO_LARGE")


def test_stale_entry_with_missing_file_is_forgotten(
    export_catalog, project: Path, isolated_user_dirs: Path
) -> None:
    service = _service(export_catalog(), isolated_user_dirs)
    service.apply(_codex(project))
    (project / AGENTS_DIR / "skills" / "review" / "SKILL.md").unlink()
    service.remove(_codex(project))
    assert not (project / STATE_DIR / "exports" / "codex.json").exists()


def test_realm_mismatch_between_exports(
    export_catalog, project: Path, isolated_user_dirs: Path
) -> None:
    _service(export_catalog(), isolated_user_dirs).apply(_kiro_global(project))
    organization = export_catalog("org", manifest=ORGANIZATION_MANIFEST)
    org_service = _service(organization, isolated_user_dirs)
    request = _kiro_global(project)
    with pytest.raises(SdlcError) as error:
        org_service.apply(request)
    assert _code(error) is ErrorCode.REALM_MISMATCH
    request = _kiro_global(project)
    with pytest.raises(SdlcError) as removal:
        org_service.remove(request)
    assert _code(removal) is ErrorCode.REALM_MISMATCH


def test_realm_mismatch_with_project_binding(
    export_catalog, project: Path, isolated_user_dirs: Path
) -> None:
    personal = export_catalog()
    bind_profile(project, CatalogLoader([personal]).load(), "java-api")
    organization = export_catalog("org", manifest=ORGANIZATION_MANIFEST)
    target = _service(organization, isolated_user_dirs)
    request = _codex(project)
    with pytest.raises(SdlcError) as error:
        target.plan(request)
    assert _code(error) is ErrorCode.REALM_MISMATCH


def test_organization_export_never_contains_personal_content(
    export_catalog, project: Path, isolated_user_dirs: Path
) -> None:
    organization = export_catalog(
        "org",
        overrides={
            TEAM_STEERING: (
                '---\nid: team-always\ntitle: Org\nversion: "1"\nstatus: approved\n'
                "inclusion: always\n---\nMARCA-ORG\n"
            )
        },
        manifest=ORGANIZATION_MANIFEST,
    )
    _service(organization, isolated_user_dirs).apply(
        _kiro_global(project, confirm_realm="organization/acme")
    )
    text = (isolated_user_dirs / KIRO_DIR / TEAM).read_text(encoding=UTF8)
    assert "MARCA-ORG" in text
    assert "realm=organization/acme catalog=test-org" in text
    assert "test-personal" not in text


def test_rejected_requests(export_catalog, project: Path, isolated_user_dirs: Path) -> None:
    service = _service(export_catalog(), isolated_user_dirs)
    request = _request(ExportClient.CODEX, ExportTarget.GLOBAL, project)
    with pytest.raises(SdlcError) as codex_global:
        service.plan(request)
    assert _code(codex_global) is ErrorCode.INVALID_ARGUMENT
    request = _codex(project / "no-existe")
    with pytest.raises(SdlcError) as missing_root:
        service.plan(request)
    assert _code(missing_root) is ErrorCode.INVALID_ARGUMENT
    target = ExportService(CatalogLoader([]).load(), {}, isolated_user_dirs)
    request = _codex(project)
    with pytest.raises(SdlcError) as no_catalog:
        target.plan(request)
    assert _code(no_catalog) is ErrorCode.CATALOG_NOT_FOUND
    relative_home = _service(export_catalog(), isolated_user_dirs, {"KIRO_HOME": "relativo"})
    request = _kiro_global(project)
    with pytest.raises(SdlcError) as kiro_home:
        relative_home.plan(request)
    assert _code(kiro_home) is ErrorCode.INVALID_ARGUMENT


def test_kiro_home_is_respected(export_catalog, project: Path, tmp_path: Path) -> None:
    kiro_home = tmp_path / "kiro-home"
    service = _service(export_catalog(), tmp_path / "home", {"KIRO_HOME": str(kiro_home)})
    report = service.apply(_kiro_global(project))
    assert report["destination"] == "$KIRO_HOME"
    assert (kiro_home / TEAM).is_file()
    assert not (tmp_path / "home" / ".kiro").exists()


def test_symlinked_destination_is_rejected(
    export_catalog, project: Path, tmp_path: Path, isolated_user_dirs: Path
) -> None:
    outside = tmp_path / "fuera"
    outside.mkdir()
    (project / AGENTS_DIR).symlink_to(outside, target_is_directory=True)
    target = _service(export_catalog(), isolated_user_dirs)
    request = _codex(project)
    with pytest.raises(SdlcError) as error:
        target.apply(request)
    assert _code(error) is ErrorCode.UNSAFE_PATH
    assert str(tmp_path) not in error.value.message
    assert list(outside.iterdir()) == []
    assert not (project / AGENTS).exists()


def _tamper(manifest_path: Path, **changes: object) -> None:
    manifest = json.loads(manifest_path.read_text(encoding=UTF8))
    manifest.update(changes)
    manifest_path.write_text(json.dumps(manifest), encoding=UTF8)


def _record(manifest_path: Path) -> dict:
    return dict(next(iter(json.loads(manifest_path.read_text(encoding=UTF8))[FILES].values())))


def test_tampered_manifest_is_rejected(
    export_catalog, project: Path, isolated_user_dirs: Path
) -> None:
    service = _service(export_catalog(), isolated_user_dirs)
    service.apply(_codex(project))
    manifest_path = project / CODEX_MANIFEST
    record = _record(manifest_path)
    request = _codex(project)
    for changes in (
        {FILES: {"README.md": record}},
        {FILES: {"../fuera.md": record}},
        {"target": "global"},
        {"client": "kiro"},
    ):
        service.apply(request)
        original = manifest_path.read_text(encoding=UTF8)
        _tamper(manifest_path, **changes)
        with pytest.raises(SdlcError) as invalid:
            service.remove(request)
        assert _code(invalid) is CONFLICT
        manifest_path.write_text(original, encoding=UTF8)
    _tamper(manifest_path, **{FILES: {".agents/skills/../../fuera.md": record}})
    with pytest.raises(SdlcError) as unsafe:
        service.remove(request)
    assert _code(unsafe) is CONFLICT
    manifest_path.write_text("{}", encoding=UTF8)
    with pytest.raises(SdlcError) as broken:
        service.plan(request)
    assert _code(broken) is CONFLICT


def test_manifest_cannot_delete_unmarked_user_files(
    export_catalog, project: Path, isolated_user_dirs: Path
) -> None:
    """M1: una entrada con la huella de un archivo del usuario no basta para borrarlo."""
    service = _service(export_catalog(), isolated_user_dirs)
    request = _codex(project)
    service.apply(request)
    user_skill = project / AGENTS_DIR / "skills" / "mio" / "SKILL.md"
    user_skill.parent.mkdir(parents=True)
    user_skill.write_text(USER_SKILL_TEXT, encoding=UTF8)
    manifest_path = project / CODEX_MANIFEST
    files = json.loads(manifest_path.read_text(encoding=UTF8))[FILES]
    files[".agents/skills/mio/SKILL.md"] = {
        **_record(manifest_path),
        "fingerprint": fingerprint(USER_SKILL_TEXT),
        "mode": "file",
    }
    _tamper(manifest_path, **{FILES: files})
    with pytest.raises(SdlcError) as error:
        service.remove(request)
    assert _code(error) is CONFLICT
    assert user_skill.read_text(encoding=UTF8) == USER_SKILL_TEXT


@pytest.mark.parametrize(
    ("agents", "hooks"),
    [
        ("# Mine", '{"description":"mio","hooks":{}}'),
        ("# Mine\n\n\n", '{"hooks":{}}'),
        ("# Mine\r\nlinea\r\n", '{"hooks": {"Stop": []}, "x": 1}'),
    ],
)
def test_remove_restores_preexisting_files_byte_for_byte(
    export_catalog, project: Path, isolated_user_dirs: Path, agents: str, hooks: str
) -> None:
    """M2: si nadie toco el archivo, el retiro devuelve el original exacto."""
    (project / AGENTS).write_bytes(agents.encode(UTF8))
    (project / CODEX_DIR).mkdir()
    (project / HOOKS).write_bytes(hooks.encode(UTF8))
    before = _snapshot(project)
    service = _service(export_catalog(), isolated_user_dirs)
    service.apply(_codex(project))
    service.apply(_codex(project))
    service.remove(_codex(project))
    after = _snapshot(project)
    assert {key: after[key] for key in before} == before
    assert not (project / AGENTS_DIR).exists()


def test_remove_keeps_user_edits_outside_the_block(
    export_catalog, project: Path, isolated_user_dirs: Path
) -> None:
    (project / AGENTS).write_text(USER_AGENTS, encoding=UTF8)
    service = _service(export_catalog(), isolated_user_dirs)
    request = _codex(project, options=ExportOptions(hooks=False))
    service.apply(request)
    with (project / AGENTS).open("a", encoding=UTF8) as handle:
        handle.write("\nNota posterior.\n")
    assert service.apply(request)[SUMMARY].get(UNCHANGED)
    service.remove(request)
    text = (project / AGENTS).read_text(encoding=UTF8)
    assert text.startswith(USER_AGENTS.rstrip("\n"))
    assert "Nota posterior." in text
    assert BLOCK_START not in text


def test_created_file_with_user_notes_is_kept_on_remove(
    export_catalog, project: Path, isolated_user_dirs: Path
) -> None:
    service = _service(export_catalog(), isolated_user_dirs)
    request = _codex(project, options=ExportOptions(hooks=False))
    service.apply(request)
    with (project / AGENTS).open("a", encoding=UTF8) as handle:
        handle.write("Nota del usuario.\n")
    service.remove(request)
    assert (project / AGENTS).read_text(encoding=UTF8).strip() == "Nota del usuario."


def test_block_deleted_by_hand_is_reported_and_restored(
    export_catalog, project: Path, isolated_user_dirs: Path
) -> None:
    service = _service(export_catalog(), isolated_user_dirs)
    request = _codex(project, options=ExportOptions(hooks=False))
    service.apply(request)
    (project / AGENTS).write_text(USER_AGENTS, encoding=UTF8)
    report = service.status(request)
    item = next(entry for entry in report[FILES] if entry["path"] == AGENTS_DISPLAY)
    assert (item[ACTION], item["state"]) == (UPDATE_ACTION, "outdated")
    service.apply(request)
    assert BLOCK_START in (project / AGENTS).read_text(encoding=UTF8)


def test_lost_manifest_cannot_authorize_remove(
    export_catalog, project: Path, isolated_user_dirs: Path
) -> None:
    """M3: un archivo identico que ya existia se conserva al retirar."""
    service = _service(export_catalog(), isolated_user_dirs)
    service.apply(_kiro_global(project))
    kiro = isolated_user_dirs / KIRO_DIR
    content = (kiro / REVIEW).read_bytes()
    # Un manifiesto perdido no autoriza una nueva adopcion ni un retiro.
    (kiro / KIRO_MANIFEST).unlink()
    with pytest.raises(SdlcError) as error:
        service.remove(_kiro_global(project))
    assert _code(error) is CONFLICT
    assert (kiro / REVIEW).read_bytes() == content


def test_block_rejects_substituted_backup_pointer(
    export_catalog, project: Path, isolated_user_dirs: Path
) -> None:
    (project / AGENTS).write_text(USER_AGENTS, encoding=UTF8)
    service = _service(export_catalog(), isolated_user_dirs)
    request = _codex(project, options=ExportOptions(hooks=False))
    service.apply(request)
    manifest_path = project / CODEX_MANIFEST
    files = json.loads(manifest_path.read_text(encoding=UTF8))[FILES]
    files[AGENTS]["original_backup"] = AGENTS
    _tamper(manifest_path, **{FILES: files})
    before = _snapshot(project)
    with pytest.raises(SdlcError) as error:
        service.remove(request)
    assert _code(error) is CONFLICT
    assert _snapshot(project) == before


def test_codex_size_limit_also_when_unchanged(
    export_catalog, project: Path, isolated_user_dirs: Path
) -> None:
    service = _service(export_catalog(), isolated_user_dirs)
    service.apply(_codex(project))
    with (project / AGENTS).open("a", encoding=UTF8) as handle:
        handle.write("x" * (32 * 1024))
    report = service.plan(_codex(project))
    item = next(entry for entry in report[FILES] if entry["path"] == AGENTS_DISPLAY)
    assert (item[ACTION], item[REASON]) == (CONFLICT_ACTION, "TOO_LARGE")


def test_reserved_marker_and_duplicate_paths_are_rejected(
    export_catalog, project: Path, isolated_user_dirs: Path
) -> None:
    marker = export_catalog(
        "marcador",
        overrides={
            TEAM_STEERING: (
                '---\nid: team-always\ntitle: T\nversion: "1"\nstatus: approved\n'
                f"inclusion: always\n---\n{BLOCK_END}\n"
            )
        },
    )
    target = _service(marker, isolated_user_dirs)
    request = _codex(project)
    with pytest.raises(SdlcError) as reserved:
        target.plan(request)
    assert _code(reserved) is ErrorCode.CATALOG_INVALID
    assert "steering:team-always" in reserved.value.message
    duplicate = export_catalog(
        "duplicado",
        overrides={
            "skills/steering-sec-auto/SKILL.md": (
                "---\nname: steering-sec-auto\ndescription: Choca\nmetadata:\n"
                "  status: approved\n---\nx\n"
            )
        },
    )
    target = _service(duplicate, isolated_user_dirs)
    request = _codex(project)
    with pytest.raises(SdlcError) as clash:
        target.plan(request)
    assert _code(clash) is ErrorCode.CATALOG_INVALID


def test_state_directory_is_never_an_export_target(project: Path) -> None:
    exporter = NativeExporter(
        Destination(project, "."),
        Realm(kind=RealmKind.PERSONAL),
        ("c",),
        clock=lambda: datetime(2026, 12, 16, tzinfo=UTC),
    )
    item = ExportItem(
        path=".sdlc-manager/exports/codex.json",
        payload="{}",
        kind=ItemKind.CONTEXT,
        mode=FileMode.FILE,
        sources=("x",),
    )
    plan = ExportPlan(client=ExportClient.CODEX, target=ExportTarget.WORKSPACE, items=(item,))
    with pytest.raises(SdlcError) as error:
        exporter.plan(plan)
    assert _code(error) is ErrorCode.UNSAFE_PATH


def test_backups_use_the_injected_clock(export_catalog, project: Path) -> None:
    catalog = CatalogLoader([export_catalog()]).load()
    assert catalog.realm is not None
    exporter = NativeExporter(
        Destination(project, "."),
        catalog.realm,
        catalog.catalog_ids,
        clock=lambda: datetime(2026, 12, 16, 1, 2, 3, tzinfo=UTC),
    )
    item = ExportItem(
        path=AGENTS, payload="cuerpo", kind=ItemKind.CONTEXT, mode=FileMode.BLOCK, sources=("x",)
    )
    plan = ExportPlan(client=ExportClient.CODEX, target=ExportTarget.WORKSPACE, items=(item,))
    (project / AGENTS).write_text(USER_AGENTS, encoding=UTF8)
    report = exporter.apply(plan)
    assert report[BACKUPS] == [
        "./.sdlc-manager/exports/backups/codex-20261216T010203000000Z/AGENTS.md"
    ]


def test_empty_plan_writes_no_manifest(
    export_catalog, project: Path, isolated_user_dirs: Path
) -> None:
    request = _request(ExportClient.KIRO, ExportTarget.WORKSPACE, project)
    report = _service(export_catalog(), isolated_user_dirs).apply(request)
    assert report[FILES] == []
    assert report["warnings"]
    assert list(project.iterdir()) == []


def test_validation_catalog_has_unique_marks(project: Path, isolated_user_dirs: Path) -> None:
    root = Settings().resolve_catalog_path("builtin:catalog-e2e")
    catalog = CatalogLoader([root]).load()
    bind_profile(project, catalog, "e2e-perfil")
    service = ExportService(catalog, {}, isolated_user_dirs)
    service.apply(_kiro_global(project))
    service.apply(_request(ExportClient.KIRO, ExportTarget.WORKSPACE, project))
    exported = "\n".join(
        path.read_text(encoding=UTF8)
        for base in (isolated_user_dirs / KIRO_DIR, project / KIRO_DIR)
        for path in base.rglob("*.md")
    )
    for mark in ("ALWAYS-7Q2X", "WORKSPACE-W8P3", "FILEMATCH-K4M9", "AUTO-B6T2", "SKILL-N1V7"):
        assert f"SDLCM-E2E-{mark}" in exported
    assert "BORRADOR" not in exported
    assert "VERDE-WORKSPACE" in (project / KIRO_DIR / STEERING_DIR / "e2e-workspace.md").read_text(
        encoding=UTF8
    )


def test_apply_rolls_back_when_a_write_fails(
    export_catalog, project: Path, isolated_user_dirs: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sdlc_manager.infrastructure.export import exporter as exporter_module

    service = _service(export_catalog(), isolated_user_dirs)
    original_write = exporter_module.atomic_write
    writes = 0

    def fail_second_write(path: Path, content: str, **kwargs: object) -> None:
        nonlocal writes
        writes += 1
        if writes == 2:
            raise OSError("fallo simulado")
        original_write(path, content, **kwargs)

    monkeypatch.setattr(exporter_module, "atomic_write", fail_second_write)
    before = _snapshot(project)
    with pytest.raises(OSError, match="fallo simulado"):
        service.apply(_codex(project))
    assert _snapshot(project) == before
