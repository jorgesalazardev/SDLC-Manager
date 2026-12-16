"""SPEC-013 Requirement 2: seleccion pura de steerings."""

from __future__ import annotations

import time
from typing import Any

import pytest

from sdlc_manager.domain.catalog import Steering
from sdlc_manager.engines import steering_selector
from sdlc_manager.engines.steering_selector import (
    GlobPatternError,
    SelectionContext,
    glob_matches,
    select,
    validate_glob,
)

ALWAYS = "always"
JAVA_RESOURCES = "**/*Resource.java"
MANUAL = "manual"
FILE_MATCH = "fileMatch"
BRACES = "{a,b}"
JAVA_PROFILE = "java-quarkus"
DEVELOPMENT = "development"


def steering(identifier: str, inclusion: str = ALWAYS, **extra: Any) -> Steering:
    data: dict[str, Any] = {
        "id": identifier,
        "title": identifier,
        "version": "1",
        "status": "approved",
        "inclusion": inclusion,
        "body": "cuerpo",
        **extra,
    }
    return Steering.model_validate(data)


def ids(items: tuple[Steering, ...]) -> list[str]:
    return [item.id for item in items]


def test_each_inclusion_mode() -> None:
    steerings = [
        steering(ALWAYS),
        steering("java", FILE_MATCH, fileMatchPattern=[JAVA_RESOURCES]),
        steering("docs", FILE_MATCH, fileMatchPattern=["docs/*.md"]),
        steering(MANUAL, MANUAL),
        steering("auto", "auto", name="seguridad", description="Revisar seguridad"),
        steering("draft", status="draft"),
        steering("rejected", status="rejected"),
    ]

    plain = select(steerings, SelectionContext(files=["src/main/java/a/UserResource.java"]))
    assert ids(plain.included) == [ALWAYS, "java"]
    assert ids(plain.on_demand) == [MANUAL, "auto"]

    requested = select(steerings, SelectionContext(requested=frozenset({MANUAL, "seguridad"})))
    assert ids(requested.included) == [ALWAYS, MANUAL, "auto"]
    assert requested.on_demand == ()

    by_id = select(steerings, SelectionContext(requested=frozenset({"auto"})))
    assert "auto" in ids(by_id.included)


def test_applies_to_filters_by_profile_and_phase() -> None:
    scoped = steering("scoped", applies_to={"profiles": [JAVA_PROFILE], "phases": [DEVELOPMENT]})
    assert select([scoped], SelectionContext()).included == ()
    assert select([scoped], SelectionContext(profile_id=JAVA_PROFILE)).included == ()
    assert ids(
        select([scoped], SelectionContext(profile_id=JAVA_PROFILE, phase=DEVELOPMENT)).included
    ) == ["scoped"]
    assert select([scoped], SelectionContext(profile_id="other", phase=DEVELOPMENT)).included == ()
    open_ended = steering("open")
    assert ids(select([open_ended], SelectionContext(phase="review")).included) == ["open"]


@pytest.mark.parametrize(
    ("pattern", "path", "expected"),
    [
        (JAVA_RESOURCES, "UserResource.java", True),
        (JAVA_RESOURCES, "src/a/b/UserResource.java", True),
        (JAVA_RESOURCES, "src/UserService.java", False),
        ("*.py", "main.py", True),
        ("*.py", "src/main.py", False),
        ("src/**", "src/a/b.py", True),
        ("docs/?.md", "docs/a.md", True),
        ("docs/?.md", "docs/ab.md", False),
        ("**/*.{ts,tsx}", "web/app.tsx", True),
        ("**/*.{ts,tsx}", "web/app.js", False),
        ("a+b/[x].md", "a+b/[x].md", True),
        ("src/*.py", ".\\src\\main.py", True),
        ("{unterminated", "{unterminated", True),
        ("**/x/**/y.md", "a/x/b/c/y.md", True),
        ("src/**/*.py", "src/a.py", True),
        ("src/**/*.py", "src2/a.py", False),
        ("**", "a/b/c", True),
        ("a**b", "a/x/b", True),
        ("docs/*", "docs", False),
    ],
)
def test_glob_semantics(pattern: str, path: str, expected: bool) -> None:
    assert glob_matches(pattern, path) is expected


def test_glob_with_many_wildcards_is_linear() -> None:
    started = time.perf_counter()
    assert glob_matches("*a" * 20, "a" * 59 + "b") is False
    assert glob_matches("*a" * 20, "a" * 60) is True
    assert time.perf_counter() - started < 1


def test_glob_budget_allows_exactly_the_limit() -> None:
    six_groups = BRACES * 6
    assert glob_matches(six_groups, "ababab")
    with pytest.raises(GlobPatternError):
        glob_matches(BRACES * 7, "abababa")


def test_glob_budget_stops_the_expansion_early(monkeypatch) -> None:
    calls = 0
    original = steering_selector._expand_into

    def counting(pattern: str, expanded: list[str]) -> None:
        nonlocal calls
        calls += 1
        original(pattern, expanded)

    monkeypatch.setattr(steering_selector, "_expand_into", counting)
    with pytest.raises(GlobPatternError):
        validate_glob("{a,b,c,d}" * 30)
    assert calls < 200


def test_selection_rejects_an_oversized_pattern() -> None:
    oversized = steering("glob", FILE_MATCH, fileMatchPattern=BRACES * 7)
    context = SelectionContext(files=("a.py",))
    with pytest.raises(GlobPatternError):
        select([oversized], context)
