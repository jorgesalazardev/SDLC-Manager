"""SPEC-014: compositor de get_task_context en proceso (SQLite real, catalogo ficticio)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from sdlc_manager.application.services.task_context import BUDGET_EXCEEDED, json_size
from sdlc_manager.application.task_context_schemas import TaskContext, TaskContextInput
from sdlc_manager.config import Settings
from sdlc_manager.domain.enums import KnowledgeScope, ReviewStatus
from sdlc_manager.domain.errors import ErrorCode, SdlcError
from sdlc_manager.engines.policy_engine import PolicyEvaluationError
from sdlc_manager.infrastructure.catalog.binding import bind_profile
from sdlc_manager.infrastructure.container import ApplicationContainer, build_container

ROOT = Path(__file__).parents[2]
DEVELOPMENT = "development"
PY_FILE = "src/app/main.py"
ARTIFACT = "artifacts/sample.artifact"
SECURITY_TASK = "revisar la seguridad de las entradas"
PROFILE_ID = "py"
APPROVED_SKILL = "unit-tests"
DRAFT_SKILL = "draft-skill"
MANUAL = "manual-x"
AUTO = "auto-sec"
ALWAYS = "always-a"
FILE_MATCH = "file-py"
DRAFT_STEERING = "draft-s"
TESTING_ONLY = "testing-only"
COMPONENT = "app"
CONFIG = ".sdlc-manager/config.json"
PROJECT_ID = "project_id"
FILE_CHANGED = "file_changed"
DEMO_RULE = "DEMO-001"
MISSING = "no-existe"
REVIEWER = "revisor"
STEERING = "steering"
PROJECT_B = "Proyecto B"
CATALOG_KEY = "catalog"


def binding(kind: str = "personal", **extra: str) -> dict[str, str]:
    return {"profile_id": PROFILE_ID, "kind": kind, **extra}


def steering(identifier: str, extra: str, status: str = "approved") -> str:
    return (
        f'---\nid: {identifier}\ntitle: Titulo {identifier}\nversion: "1.0.0"\n'
        f"status: {status}\n{extra}\n---\nCuerpo de {identifier}.\n"
    )


def skill(name: str, status: str, description: str) -> str:
    return (
        f"---\nname: {name}\ndescription: {description}\n"
        f'metadata:\n  status: {status}\n  version: "2.0"\n---\n# {name}\n'
    )


CATALOG_FILES = {
    f"profiles/{PROFILE_ID}.yaml": (
        f'id: {PROFILE_ID}\nname: Python\nversion: "1.0.0"\nstatus: approved\n'
        "language: { name: python }\npreferences: [Usar tipos.]\navoid: [print en stdout.]\n"
    ),
    "profiles/draft-profile.yaml": (
        'id: draft-profile\nname: Borrador\nversion: "1"\nstatus: draft\nlanguage: { name: go }\n'
    ),
    f"steerings/{ALWAYS}.md": steering(ALWAYS, "inclusion: always"),
    f"steerings/{FILE_MATCH}.md": steering(
        FILE_MATCH,
        'inclusion: fileMatch\nfileMatchPattern: "**/*.py"\n'
        f"applies_to: {{ profiles: [{PROFILE_ID}] }}",
    ),
    f"steerings/{AUTO}.md": steering(
        AUTO,
        "inclusion: auto\nname: sec-auto\ndescription: Revisar seguridad de entradas externas.\n"
        "tags: [security]",
    ),
    f"steerings/{MANUAL}.md": steering(MANUAL, "inclusion: manual"),
    f"steerings/{DRAFT_STEERING}.md": steering(DRAFT_STEERING, "inclusion: always", "draft"),
    f"steerings/{TESTING_ONLY}.md": steering(
        TESTING_ONLY, "inclusion: always\napplies_to: { phases: [testing] }"
    ),
    f"skills/{APPROVED_SKILL}/SKILL.md": skill(
        APPROVED_SKILL, "approved", "Genera pruebas unitarias."
    ),
    f"skills/{DRAFT_SKILL}/SKILL.md": skill(DRAFT_SKILL, "draft", "Revisar seguridad."),
}


class Env:
    def __init__(self, container: ApplicationContainer, root: Path, database: Path) -> None:
        self.container = container
        self.root = root
        self.database = database
        self.project = container.service.create_project("Proyecto A")

    def compose(self, **fields: object) -> TaskContext:
        return self.container.task_context.compose(TaskContextInput.model_validate(fields))

    def write_config(self, value: dict[str, object]) -> None:
        path = self.root / CONFIG
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value), encoding="utf-8")


def build_env(tmp_path: Path, catalog_paths: list[str]) -> Env:
    root = tmp_path / "proyecto"
    root.mkdir(exist_ok=True)
    database = tmp_path / "context.db"
    settings = Settings(
        database_url=f"sqlite:///{database}",
        policy_paths=[str(ROOT / "knowledge" / "rules")],
        catalog_paths=catalog_paths,
        project_root=root,
    )
    return Env(build_container(settings), root, database)


@pytest.fixture
def env(tmp_path: Path, make_catalog) -> Env:
    catalog = make_catalog("catalogo", CATALOG_FILES)
    environment = build_env(tmp_path, [str(catalog)])
    environment.write_config({PROJECT_ID: str(environment.project.id)})
    bind_profile(environment.root, environment.container.catalog, PROFILE_ID)
    return environment


def ids(items: tuple) -> list[str]:
    return [item.id for item in items]


def warning_codes(context: TaskContext) -> list[str]:
    return [item.code for item in context.warnings]


def error_of(env: Env, **fields: object) -> SdlcError:
    request = TaskContextInput.model_validate(fields)
    with pytest.raises(SdlcError) as raised:
        env.container.task_context.compose(request)
    return raised.value


def test_one_call_returns_every_piece(env: Env) -> None:
    context = env.compose(phase=DEVELOPMENT, files=[PY_FILE, ARTIFACT], task=SECURITY_TASK)
    assert context.project_id == str(env.project.id)
    assert context.event == FILE_CHANGED
    assert context.realm is not None
    assert context.realm.kind == "personal"
    assert context.profile is not None
    assert context.profile.id == PROFILE_ID
    assert context.profile.origin.matched_by == "binding"
    assert context.profile.origin.catalog_id == "test-personal"
    assert ids(context.steerings) == [ALWAYS, FILE_MATCH, AUTO]
    assert [item.origin.matched_by for item in context.steerings] == [
        "always",
        "fileMatch",
        "auto_terms",
    ]
    assert DEMO_RULE in ids(context.rules)
    assert [item.code for item in context.gates] == ["development_start"]
    assert context.gates[0].origin.matched_by == "stage"
    assert context.skills == ()
    assert context.truncated is False
    assert context.warnings == ()


def test_requested_items_and_unknown_names_without_revealing_drafts(env: Env) -> None:
    requested = [MANUAL, APPROVED_SKILL, DRAFT_SKILL, DRAFT_STEERING, MISSING]
    context = env.compose(phase=DEVELOPMENT, include_manual=requested)
    assert MANUAL in ids(context.steerings)
    assert ids(context.skills) == [APPROVED_SKILL]
    assert context.skills[0].origin.version == "2.0"
    assert context.skills[0].prompt.startswith(f"# {APPROVED_SKILL}")
    messages = [item.message for item in context.warnings]
    assert sorted(messages) == sorted(
        f"No hay un steering ni un skill aprobado con id {name}"
        for name in (DRAFT_SKILL, DRAFT_STEERING, MISSING)
    )
    dumped = json.dumps(context.model_dump(mode="json"))
    assert "Cuerpo de draft-s" not in dumped
    assert "draft-profile" not in dumped


def test_skills_match_by_terms(env: Env) -> None:
    context = env.compose(phase="testing", task="agregar pruebas unitarias")
    assert ids(context.skills) == [APPROVED_SKILL]
    assert context.skills[0].origin.matched_by == "auto_terms"
    assert TESTING_ONLY in ids(context.steerings)


def test_rules_and_practices_match_the_existing_tools(env: Env) -> None:
    service = env.container.service
    practice = service.register_practice(
        title="Revisar artefactos",
        context="Cambios de artefactos",
        triggers={"event": FILE_CHANGED, "file_extensions": [".artifact"]},
        intervention_message="Compara con la base",
        severity="MEDIUM",
        scope=KnowledgeScope.PROJECT,
        project_id=env.project.id,
    )
    service.review_practice(practice.id, ReviewStatus.APPROVED, REVIEWER)
    context = env.compose(phase=DEVELOPMENT, files=[ARTIFACT])
    expected_rules = service.get_applicable_rules(
        project_id=env.project.id,
        event=FILE_CHANGED,
        stage=DEVELOPMENT,
        changed_files=[ARTIFACT],
        component="artifacts",
    )
    expected_practices = service.get_applicable_practices(
        {
            "event": FILE_CHANGED,
            "stage": DEVELOPMENT,
            "changed_files": [ARTIFACT],
            "component": "artifacts",
            PROJECT_ID: str(env.project.id),
        }
    )
    assert sorted(ids(context.rules)) == sorted(item["id"] for item in expected_rules)
    assert ids(context.practices) == [str(item.id) for item in expected_practices]
    assert ids(context.practices) == [str(practice.id)]


def test_other_project_data_is_isolated(env: Env) -> None:
    service = env.container.service
    other = service.create_project(PROJECT_B)
    practice = service.register_practice(
        title="Solo B",
        context="B",
        triggers={},
        intervention_message="Solo para B",
        severity="LOW",
        scope=KnowledgeScope.PROJECT,
        project_id=other.id,
    )
    service.review_practice(practice.id, ReviewStatus.APPROVED, REVIEWER)
    mine = register_experience(env, "Leccion A", env.project.id)
    register_experience(env, "Leccion B", other.id)
    context = env.compose(phase=DEVELOPMENT, files=[PY_FILE])
    assert context.practices == ()
    assert ids(context.experiences) == [str(mine)]
    assert context.experiences[0].origin.matched_by == "component"


def register_experience(env: Env, title: str, project_id: UUID) -> UUID:
    service = env.container.service
    experience = service.register_experience(
        title=title,
        context="contexto",
        problem="problema",
        root_cause="causa",
        solution="solucion",
        lesson_learned="leccion",
        component=COMPONENT,
        tags=[],
        related_policy_ids=[],
        scope=KnowledgeScope.PROJECT,
        project_id=project_id,
    )
    service.review_experience(experience.id, ReviewStatus.APPROVED, REVIEWER)
    return experience.id


def test_experiences_are_limited_and_ordered(env: Env) -> None:
    created = [register_experience(env, f"Leccion {index}", env.project.id) for index in range(7)]
    first = env.compose(phase=DEVELOPMENT, files=[PY_FILE])
    second = env.compose(phase=DEVELOPMENT, files=[PY_FILE])
    assert len(first.experiences) == 5
    assert set(ids(first.experiences)) <= {str(item) for item in created}
    assert first == second


def test_budget_omits_by_inverse_priority(env: Env) -> None:
    full = env.compose(phase=DEVELOPMENT, files=[PY_FILE, ARTIFACT], task=SECURITY_TASK)
    limit = json_size(full) - 1
    trimmed = env.compose(
        phase=DEVELOPMENT, files=[PY_FILE, ARTIFACT], task=SECURITY_TASK, max_chars=limit
    )
    assert trimmed.truncated is True
    assert trimmed.omitted[0].piece == STEERING
    assert trimmed.omitted[0].id == AUTO
    assert json_size(trimmed) <= limit
    tight = env.compose(phase=DEVELOPMENT, files=[PY_FILE, ARTIFACT], max_chars=500)
    assert [item.piece for item in tight.omitted] == [STEERING, STEERING, "profile"]
    assert DEMO_RULE in ids(tight.rules)
    assert tight.gates != ()
    assert BUDGET_EXCEEDED in warning_codes(tight)


def test_same_input_same_answer_and_no_writes(env: Env) -> None:
    before = hashlib.sha256(env.database.read_bytes()).hexdigest()
    first = env.compose(phase=DEVELOPMENT, files=[PY_FILE], task=SECURITY_TASK)
    second = env.compose(phase=DEVELOPMENT, files=[PY_FILE], task=SECURITY_TASK)
    assert first == second
    assert hashlib.sha256(env.database.read_bytes()).hexdigest() == before


def test_project_id_comes_from_the_project_config(env: Env) -> None:
    assert env.compose(phase=DEVELOPMENT).project_id == str(env.project.id)
    env.write_config({PROJECT_ID: "no-es-uuid"})
    assert error_of(env, phase=DEVELOPMENT).code is ErrorCode.INVALID_ARGUMENT
    env.write_config({})
    error = error_of(env, phase=DEVELOPMENT)
    assert error.code is ErrorCode.INVALID_ARGUMENT
    assert str(env.root) not in error.message


def test_unknown_project_is_an_error(env: Env) -> None:
    error = error_of(env, phase=DEVELOPMENT, project_id=str(uuid4()))
    assert error.code is ErrorCode.PROJECT_NOT_FOUND


def test_binding_of_another_project_is_not_used(env: Env) -> None:
    other = env.container.service.create_project(PROJECT_B)
    context = env.compose(phase=DEVELOPMENT, project_id=str(other.id))
    assert context.profile is None
    assert warning_codes(context) == ["PROFILE_PROJECT_MISMATCH"]


def test_binding_of_another_realm_is_not_used(env: Env) -> None:
    env.write_config(
        {
            PROJECT_ID: str(env.project.id),
            CATALOG_KEY: {
                "profile_id": PROFILE_ID,
                "kind": "organization",
                "organization_id": "acme",
            },
        }
    )
    context = env.compose(phase=DEVELOPMENT, files=[PY_FILE])
    assert context.profile is None
    assert warning_codes(context) == ["PROFILE_NOT_BOUND"]
    assert FILE_MATCH not in ids(context.steerings)


def test_broken_config_is_a_warning_when_project_id_is_given(env: Env) -> None:
    (env.root / CONFIG).write_text("{roto", encoding="utf-8")
    context = env.compose(phase=DEVELOPMENT, project_id=str(env.project.id))
    assert context.profile is None
    assert warning_codes(context) == [ErrorCode.INVALID_ARGUMENT.value]
    assert str(env.root) not in context.warnings[0].message


def test_without_catalog_it_warns_instead_of_returning_nothing(tmp_path: Path) -> None:
    environment = build_env(tmp_path, [])
    context = environment.compose(
        phase=DEVELOPMENT, files=[ARTIFACT], project_id=str(environment.project.id)
    )
    assert context.realm is None
    assert warning_codes(context) == ["CATALOG_NOT_CONFIGURED"]
    assert DEMO_RULE in ids(context.rules)


def test_engine_failures_become_warnings(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    service = env.container.service

    def broken_rules(**_: object) -> list[dict[str, object]]:
        raise PolicyEvaluationError("condicion invalida")

    def broken_practices(_: dict[str, object]) -> list[object]:
        raise RuntimeError("/ruta/secreta")

    monkeypatch.setattr(service, "get_applicable_rules", broken_rules)
    monkeypatch.setattr(service, "get_applicable_practices", broken_practices)
    context = env.compose(phase=DEVELOPMENT, files=[PY_FILE])
    assert warning_codes(context) == [
        ErrorCode.POLICY_EVALUATION_ERROR.value,
        ErrorCode.INTERNAL_ERROR.value,
    ]
    assert "/ruta/secreta" not in json.dumps(context.model_dump(mode="json"))
    assert context.steerings != ()


def test_phase_and_event_resolution(env: Env) -> None:
    as_event = env.compose(phase="session_started")
    assert as_event.event == "session_started"
    assert as_event.gates == ()
    alias = env.compose(phase=DEVELOPMENT, event="file_change")
    assert alias.event == FILE_CHANGED
    assert env.compose(phase=DEVELOPMENT).event is None
    assert error_of(env, phase="no_existe").code is ErrorCode.INVALID_ARGUMENT
    assert error_of(env, phase=DEVELOPMENT, event="otro").code is ErrorCode.INVALID_ARGUMENT


def test_paths_are_never_revealed(env: Env) -> None:
    context = env.compose(phase=DEVELOPMENT, files=[PY_FILE], include_manual=[MISSING])
    dumped = json.dumps(context.model_dump(mode="json"))
    assert str(env.root) not in dumped
    assert str(env.database.parent) not in dumped


def test_binding_without_project_id_is_not_shared(env: Env) -> None:
    env.write_config(
        {CATALOG_KEY: binding()},
    )
    other = env.container.service.create_project(PROJECT_B)
    context = env.compose(phase=DEVELOPMENT, files=[PY_FILE], project_id=str(other.id))
    assert context.profile is None
    assert warning_codes(context) == ["PROFILE_PROJECT_UNVERIFIED"]
    assert FILE_MATCH not in ids(context.steerings)


def test_invalid_configured_project_id_is_reported_as_invalid(env: Env) -> None:
    env.write_config({PROJECT_ID: "no-es-uuid", CATALOG_KEY: binding()})
    context = env.compose(phase=DEVELOPMENT, project_id=str(env.project.id))
    assert context.profile is None
    assert warning_codes(context) == [ErrorCode.INVALID_ARGUMENT.value]


def test_skills_ignore_phase_only_terms(env: Env) -> None:
    # "testing" coincide con la fase, pero los skills solo se eligen por la tarea (D-45).
    context = env.compose(phase="testing")
    assert context.skills == ()


def test_catalog_piece_failures_become_warnings(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*_: object, **__: object) -> None:
        raise RuntimeError("fallo")

    monkeypatch.setattr("sdlc_manager.application.services.task_context.select", broken)
    context = env.compose(phase=DEVELOPMENT, files=[PY_FILE])
    assert context.steerings == ()
    assert warning_codes(context) == [ErrorCode.INTERNAL_ERROR.value]
