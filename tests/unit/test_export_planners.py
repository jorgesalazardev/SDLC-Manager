"""Planificadores de Kiro, Codex y Claude Code (SPEC-015, Requirements 3 a 5)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from sdlc_manager.domain.catalog import Catalog, Realm, RealmKind, Steering
from sdlc_manager.domain.errors import ErrorCode, SdlcError
from sdlc_manager.infrastructure.catalog.loader import CatalogLoader
from sdlc_manager.infrastructure.export.claude import plan_claude
from sdlc_manager.infrastructure.export.codex import AGENTS_MAX_BYTES, plan_codex
from sdlc_manager.infrastructure.export.kiro import PROFILE_NOT_BOUND, plan_kiro
from sdlc_manager.infrastructure.export.model import (
    ExportOptions,
    ExportPlan,
    ExportSource,
    ExportTarget,
    FileMode,
    ItemKind,
    Support,
)
from sdlc_manager.infrastructure.export.primitives import HOOK_MARKER, MANAGED_MARKER
from sdlc_manager.infrastructure.export.render import (
    MAX_SKILL_NAME,
    SCRIPTS_NOT_EXPORTED,
    generated_skill_name,
    provenance,
)

KIRO_HOOK = "hooks/sdlc-manager-context.json"
NOTES_MANUAL = "steering/notes-manual.md"
SEC_AUTO = "steering/sec-auto.md"
TEAM = "steering/team-always.md"
HOOKS_FIELD = "hooks"
REST_MARK = "MARCA-API-REST"
CODEX_HOOKS = ".codex/hooks.json"

AGENTS = "AGENTS.md"
CLAUDE = "CLAUDE.md"
DRAFT_MARKS = ("MARCA-BORRADOR", "MARCA-SKILL-BORRADOR", "MARCA-SKILL-SIN-ESTADO")
REVIEW = "skills/review/SKILL.md"
FRONT = "---\n"
ALWAYS_HEADER = "---\ninclusion: always\n---\n"


def _source(root: Path, options: ExportOptions | None = None, bound: bool = True) -> ExportSource:
    catalog = CatalogLoader([root]).load()
    assert catalog.realm is not None
    profile = catalog.approved_profile("java-api") if bound else None
    return ExportSource(catalog, catalog.realm, profile, options or ExportOptions())


def _by_path(plan: ExportPlan) -> dict[str, str]:
    return {item.path: item.payload for item in plan.items}


def _all_payloads(plan: ExportPlan) -> str:
    return "\n".join(item.payload for item in plan.items)


def test_kiro_global_exports_realm_rules_skills_and_hook(export_catalog) -> None:
    plan = plan_kiro(_source(export_catalog()), ExportTarget.GLOBAL)
    files = _by_path(plan)
    assert sorted(files) == [
        KIRO_HOOK,
        REVIEW,
        NOTES_MANUAL,
        SEC_AUTO,
        TEAM,
    ]
    # Kiro exige el front matter en la primera linea.
    assert all(text.startswith(FRONT) for path, text in files.items() if path.endswith(".md"))
    assert files[TEAM].startswith(ALWAYS_HEADER)
    assert 'name: "sec-auto"\ndescription: "Revisar secretos"' in files[SEC_AUTO]
    assert "inclusion: manual" in files[NOTES_MANUAL]
    assert "realm=personal catalog=test-personal source=steering:team-always" in (files[TEAM])
    hook = json.loads(files[KIRO_HOOK])
    assert hook["version"] == "v1"
    assert hook[HOOKS_FIELD][0]["trigger"] == "SessionStart"
    assert "--phase development --format hook" in hook[HOOKS_FIELD][0]["action"]["command"]
    items = {item.path: item for item in plan.items}
    assert items[KIRO_HOOK].kind is ItemKind.ACTIVATION
    assert items[REVIEW].degradations == (SCRIPTS_NOT_EXPORTED,)
    assert not any(mark in _all_payloads(plan) for mark in DRAFT_MARKS)
    assert REST_MARK not in _all_payloads(plan)
    assert any("resources" in note for note in plan.notes)


def test_kiro_workspace_exports_profile_and_profile_rules(export_catalog) -> None:
    plan = plan_kiro(_source(export_catalog()), ExportTarget.WORKSPACE)
    files = _by_path(plan)
    assert sorted(files) == [
        ".kiro/steering/api-always.md",
        ".kiro/steering/api-rest.md",
        ".kiro/steering/sdlc-stack-profile.md",
    ]
    assert 'fileMatchPattern: ["**/*Resource.java"]' in files[".kiro/steering/api-rest.md"]
    profile = files[".kiro/steering/sdlc-stack-profile.md"]
    assert profile.startswith(ALWAYS_HEADER)
    assert "- Lenguaje: java 21" in profile
    assert "MARCA-PERFIL-EVITA" in profile
    assert plan.warnings == ()
    rest = next(item for item in plan.items if item.path.endswith("api-rest.md"))
    assert any("phases" in text for text in rest.degradations)


def test_kiro_workspace_without_profile_warns(export_catalog) -> None:
    plan = plan_kiro(_source(export_catalog(), bound=False), ExportTarget.WORKSPACE)
    assert all(item.path.startswith(".kiro/") for item in plan.items)
    assert plan.warnings == (PROFILE_NOT_BOUND,)
    options = ExportOptions(include_global_content=True)
    expanded = plan_kiro(_source(export_catalog(), options, bound=False), ExportTarget.WORKSPACE)
    assert any(item.path == ".kiro/skills/review/SKILL.md" for item in expanded.items)
    assert any(item.path == ".kiro/hooks/sdlc-manager-context.json" for item in expanded.items)


def test_kiro_cli_fallback_and_no_hooks(export_catalog) -> None:
    options = ExportOptions(cli_fallback=True, hooks=False)
    plan = plan_kiro(_source(export_catalog(), options), ExportTarget.GLOBAL)
    files = _by_path(plan)
    assert KIRO_HOOK not in files
    assert files[SEC_AUTO].startswith(ALWAYS_HEADER)
    assert "inclusion: manual" in files[NOTES_MANUAL]
    auto = next(item for item in plan.items if item.path == SEC_AUTO)
    assert auto.support is Support.PARTIAL
    assert not any("PATH" in note for note in plan.notes)
    workspace = plan_kiro(_source(export_catalog(), options), ExportTarget.WORKSPACE)
    rest = next(item for item in workspace.items if item.path.endswith("api-rest.md"))
    assert rest.payload.startswith(ALWAYS_HEADER)


def test_codex_plan(export_catalog) -> None:
    plan = plan_codex(_source(export_catalog()), ExportTarget.WORKSPACE)
    items = {item.path: item for item in plan.items}
    assert sorted(items) == [
        ".agents/skills/review/SKILL.md",
        ".agents/skills/steering-notes-manual/SKILL.md",
        ".agents/skills/steering-notes-manual/agents/openai.yaml",
        ".agents/skills/steering-sec-auto/SKILL.md",
        CODEX_HOOKS,
        AGENTS,
    ]
    block = items[AGENTS]
    assert block.mode is FileMode.BLOCK
    assert block.max_bytes == AGENTS_MAX_BYTES
    assert block.support is Support.PARTIAL
    for mark in (
        "MARCA-TEAM-ALWAYS",
        "MARCA-API-ALWAYS",
        REST_MARK,
        "MARCA-PERFIL-PREFIERE",
    ):
        assert mark in block.payload
    assert "solo al trabajar con `**/*Resource.java`" in block.payload
    assert "`steering-sec-auto` (.agents/skills): Revisar secretos" in block.payload
    assert "`steering-notes-manual` (.agents/skills): Notas" in block.payload
    generated = items[".agents/skills/steering-sec-auto/SKILL.md"]
    assert generated.support is Support.PARTIAL
    assert generated.payload.startswith('---\nname: "steering-sec-auto"')
    hook = json.loads(items[CODEX_HOOKS].payload)
    assert HOOK_MARKER in hook["SessionStart"][0][HOOKS_FIELD][0]["statusMessage"]
    assert not any(mark in _all_payloads(plan) for mark in DRAFT_MARKS)
    no_hooks = plan_codex(
        _source(export_catalog(), ExportOptions(hooks=False)), ExportTarget.WORKSPACE
    )
    assert CODEX_HOOKS not in _by_path(no_hooks)


def test_codex_block_without_profile_or_degradations(make_catalog) -> None:
    root = make_catalog(
        "minimo",
        {
            "steerings/solo.md": (
                '---\nid: solo\ntitle: Solo\nversion: "1"\nstatus: approved\n'
                "inclusion: always\n---\ncuerpo\n"
            )
        },
    )
    catalog = CatalogLoader([root]).load()
    assert catalog.realm is not None
    source = ExportSource(catalog, catalog.realm, None, ExportOptions(hooks=False))
    plan = plan_codex(source, ExportTarget.WORKSPACE)
    assert [item.path for item in plan.items] == [AGENTS]
    assert plan.items[0].support is Support.NATIVE
    assert "Bajo demanda" not in plan.items[0].payload


def test_claude_plan(export_catalog) -> None:
    plan = plan_claude(_source(export_catalog()), ExportTarget.WORKSPACE)
    items = {item.path: item for item in plan.items}
    assert sorted(items) == [
        ".claude/rules/api-rest.md",
        ".claude/skills/review/SKILL.md",
        ".claude/skills/steering-notes-manual/SKILL.md",
        ".claude/skills/steering-sec-auto/SKILL.md",
        CLAUDE,
    ]
    assert items[CLAUDE].support is Support.NOT_VERIFIED
    assert REST_MARK not in items[CLAUDE].payload
    rule = items[".claude/rules/api-rest.md"].payload
    assert rule.startswith('---\npaths: ["**/*Resource.java"]\n---\n')
    assert items[".claude/skills/review/SKILL.md"].support is Support.NOT_VERIFIED
    assert not any(item.kind is ItemKind.ACTIVATION for item in plan.items)


def test_skill_document_front_matter(export_catalog) -> None:
    plan = plan_kiro(_source(export_catalog()), ExportTarget.GLOBAL)
    skill = _by_path(plan)[REVIEW]
    assert skill.startswith(
        '---\nname: "review"\ndescription: "Revisa cambios"\nlicense: "MIT"\n'
        'metadata: {"status": "approved"}\n---\n'
    )
    assert MANAGED_MARKER in skill


def test_export_options_reject_unsafe_phase() -> None:
    with pytest.raises(SdlcError) as error:
        ExportOptions(hook_phase="dev; rm -rf /")
    assert error.value.code is ErrorCode.INVALID_ARGUMENT


def test_generated_skill_name_is_truncated() -> None:
    steering = Steering.model_validate(
        {
            "id": "a" * 54 + "-bcde",
            "title": "Largo",
            "version": "1",
            "status": "approved",
            "inclusion": "manual",
            "body": "x",
        },
        strict=False,
    )
    name = generated_skill_name(steering)
    assert len(name) == MAX_SKILL_NAME - 1
    assert not name.endswith("-")


def test_provenance_without_origin() -> None:
    catalog = Catalog(realm=Realm(kind=RealmKind.PERSONAL))
    assert "catalog=desconocido" in provenance(
        catalog, Realm(kind=RealmKind.PERSONAL), "skill", "x"
    )


def test_profile_without_language_version(make_catalog) -> None:
    root = make_catalog(
        "sin-version",
        {
            "profiles/simple.yaml": (
                'id: simple\nname: Simple\nversion: "1"\nstatus: approved\nlanguage: { name: go }\n'
            )
        },
    )
    catalog = CatalogLoader([root]).load()
    assert catalog.realm is not None
    profile = catalog.approved_profile("simple")
    source = ExportSource(catalog, catalog.realm, profile, ExportOptions(hooks=False))
    block = plan_codex(source, ExportTarget.WORKSPACE).items[0].payload
    assert "- Lenguaje: go\n" in block + "\n"
    assert "Frameworks" not in block
