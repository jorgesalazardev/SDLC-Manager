"""SPEC-014: piezas puras de get_task_context (terminos, selector, esquema y hook)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from sdlc_manager.application.services.task_context import _Collector, _gates
from sdlc_manager.application.services.task_context_hook import (
    HOOK_BUDGET,
    TRUNCATION_MARK,
    render_hook,
)
from sdlc_manager.application.task_context_schemas import (
    ContextWarning,
    GateItem,
    OmittedItem,
    Origin,
    ProfileItem,
    SteeringItem,
    TaskContext,
    TaskContextInput,
)
from sdlc_manager.domain.catalog import Steering
from sdlc_manager.engines.steering_selector import SelectionContext, auto_terms, select
from sdlc_manager.engines.term_matcher import terms_of

PHASE = "development"
PHASE_KEY = "phase"
FILES_KEY = "files"
VERSION = "version"
REVISION = "revision"
ORIGIN = Origin(matched_by="always")


def auto_steering() -> Steering:
    return Steering.model_validate(
        {
            "id": "sec",
            "title": "Seguridad",
            VERSION: "1",
            "status": "approved",
            "inclusion": "auto",
            "name": "security-review",
            "description": "Revisión de entradas externas",
            "tags": ["owasp"],
            "body": "texto",
        },
        strict=False,
    )


def test_terms_fold_accents_and_drop_stopwords() -> None:
    assert terms_of("Revisión de los Cambios", None, "") == frozenset({REVISION, "cambios"})
    assert terms_of("story_refinement".replace("_", " ")) == frozenset({"story", "refinement"})


def test_auto_steering_matches_by_terms_only_when_terms_are_given() -> None:
    steering = auto_steering()
    assert auto_terms(steering) >= {"security", "review", REVISION, "owasp"}
    without_terms = select([steering], SelectionContext(phase=PHASE))
    assert without_terms.included == ()
    assert without_terms.on_demand == (steering,)
    with_terms = select([steering], SelectionContext(phase=PHASE, terms=terms_of(REVISION)))
    assert with_terms.included == (steering,)


@pytest.mark.parametrize(
    "fields",
    [
        {PHASE_KEY: PHASE, FILES_KEY: [""]},
        {PHASE_KEY: PHASE, FILES_KEY: ["/etc/passwd"]},
        {PHASE_KEY: PHASE, FILES_KEY: ["../fuera.py"]},
        {PHASE_KEY: PHASE, FILES_KEY: ["a.py"] * 201},
        {PHASE_KEY: PHASE, "task": "x" * 2001},
        {PHASE_KEY: PHASE, "max_chars": 100},
        {PHASE_KEY: PHASE, "max_chars": 20001},
        {PHASE_KEY: PHASE, "include_manual": ["Con Espacios"]},
        {PHASE_KEY: "Fase Mala"},
        {PHASE_KEY: PHASE, "otro": 1},
    ],
)
def test_invalid_input_is_rejected(fields: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        TaskContextInput.model_validate(fields)


def context_with(**fields: object) -> TaskContext:
    return TaskContext.model_validate({"project_id": "p", PHASE_KEY: PHASE, **fields})


def test_hook_renders_pieces_in_priority_order() -> None:
    profile = ProfileItem(
        id="py",
        name="Python",
        language="python",
        frameworks=("mcp",),
        build="uv",
        preferences=("Usar tipos",),
        avoid=("print",),
        origin=ORIGIN,
    )
    context = context_with(
        profile=profile,
        gates=(GateItem(code="g", required=False, checks=("c",), origin=ORIGIN),),
        omitted=(OmittedItem(piece="skill", id="s"),),
        warnings=(
            ContextWarning(code="W", piece="profile", message="m"),
            ContextWarning(code="C", piece="catalog", message="m1"),
            ContextWarning(code="C", piece="catalog", message="m2"),
        ),
    )
    text = render_hook(context)
    assert text.index("## Gates") < text.index("## Perfil: Python")
    assert "- Stack: python, mcp, uv" in text
    assert "- g (opcional): c" in text
    assert "Omitidos por presupuesto: 1 (detalle en --format json)" in text
    assert "Advertencias: W (profile); C (catalog) x2" in text


def test_hook_never_exceeds_the_budget_and_keeps_the_summary() -> None:
    big = SteeringItem(id="s", title="Grande", inclusion="always", body="x" * 5000, origin=ORIGIN)
    warning = ContextWarning(code="POLICY_EVALUATION_ERROR", piece="rule", message="m")
    context = context_with(steerings=(big,), warnings=(warning,))
    text = render_hook(context)
    assert len(text) <= HOOK_BUDGET
    assert TRUNCATION_MARK in text
    assert text.endswith("Advertencias: POLICY_EVALUATION_ERROR (rule)\n")
    assert len(render_hook(context, budget=10)) == 10
    assert render_hook(context_with()) == f"# Contexto SDLC: fase {PHASE}\n"


def test_disabled_gates_are_not_listed() -> None:
    collector = _Collector()
    stage = {
        "gates": [
            {"code": "on", "enabled": True, "required": True, "checks": ["a"]},
            {"code": "off", "enabled": False, "required": True, "checks": ["b"]},
        ]
    }
    _gates(stage, {VERSION: "1.0.0"}, collector)
    _gates(None, {VERSION: "1.0.0"}, collector)
    assert [entry.key for entry in collector.entries] == ["on"]
