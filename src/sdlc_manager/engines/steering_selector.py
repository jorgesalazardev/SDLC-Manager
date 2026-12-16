"""Seleccion pura de steerings (SPEC-013, Requirement 2); la reutiliza SPEC-014.

Es una regla de aplicacion: vive en engines/ y no depende de infraestructura.

- always: siempre, si pasa los filtros.
- fileMatch: solo si algun archivo del contexto coincide con fileMatchPattern.
- manual y auto: solo si se piden por id (o por name en auto); si no, quedan como
  disponibles bajo demanda para que el agente decida.
- auto con terminos (SPEC-014): tambien se incluye si algun termino de la tarea
  (fase y texto) coincide con su name, description o tags. Sin terminos, no cambia.
- applies_to: una lista no vacia exige que el contexto traiga ese valor y coincida.
- Nunca se seleccionan steerings que no esten aprobados.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from functools import lru_cache

from ..domain.catalog import InclusionMode, ItemStatus, Steering
from .term_matcher import terms_of

# Tokens del glob. Se compara con un automata (tiempo lineal en ruta x patron) para que
# un patron con muchos comodines no provoque backtracking exponencial.
_LITERAL, _ONE, _SEGMENT, _ANY, _DIRS = range(5)
# Presupuesto de alternativas de {a,b}: se aplica durante la expansion (D-35).
MAX_GLOB_ALTERNATIVES = 64
Token = tuple[int, str]


class GlobPatternError(ValueError):
    """El patron excede el presupuesto de alternativas; se rechaza, no se recorta."""

    def __init__(self) -> None:
        super().__init__(
            f"el patron genera mas de {MAX_GLOB_ALTERNATIVES} alternativas con {{a,b}}"
        )


@dataclass(frozen=True, slots=True)
class SelectionContext:
    profile_id: str | None = None
    phase: str | None = None
    files: Sequence[str] = ()
    requested: frozenset[str] = field(default_factory=frozenset)
    # Terminos de la tarea (term_matcher.terms_of); vacio desactiva la coincidencia auto.
    terms: frozenset[str] = field(default_factory=frozenset)


@dataclass(frozen=True, slots=True)
class Selection:
    included: tuple[Steering, ...] = ()
    on_demand: tuple[Steering, ...] = ()


def select(steerings: Iterable[Steering], context: SelectionContext) -> Selection:
    files = [_normalize(item) for item in context.files]
    included: list[Steering] = []
    on_demand: list[Steering] = []
    for steering in steerings:
        if steering.status is not ItemStatus.APPROVED or not _applies(steering, context):
            continue
        if _is_included(steering, context, files):
            included.append(steering)
        elif steering.inclusion in {InclusionMode.MANUAL, InclusionMode.AUTO}:
            on_demand.append(steering)
    return Selection(tuple(included), tuple(on_demand))


def glob_matches(pattern: str, path: str) -> bool:
    """Glob de rutas: '*' y '?' no cruzan '/', '**' cruza directorios, '{a,b}' alterna.

    Lanza GlobPatternError si el patron excede el presupuesto de alternativas.
    """
    target = _normalize(path)
    return any(_matches(tokens, target) for tokens in _compile(pattern))


def validate_glob(pattern: str) -> None:
    """Compila el patron para rechazarlo al cargar el catalogo, no al seleccionar."""
    _compile(pattern)


def _applies(steering: Steering, context: SelectionContext) -> bool:
    profiles = steering.applies_to.profiles
    phases = steering.applies_to.phases
    if profiles and context.profile_id not in profiles:
        return False
    return not phases or context.phase in phases


def _is_included(steering: Steering, context: SelectionContext, files: list[str]) -> bool:
    mode = steering.inclusion
    if mode is InclusionMode.ALWAYS:
        return True
    if mode is InclusionMode.FILE_MATCH:
        return any(
            glob_matches(pattern, path) for pattern in steering.file_match_pattern for path in files
        )
    names = {steering.id, steering.name} if mode is InclusionMode.AUTO else {steering.id}
    if names & context.requested:
        return True
    return mode is InclusionMode.AUTO and bool(context.terms & auto_terms(steering))


def auto_terms(steering: Steering) -> frozenset[str]:
    """Terminos con los que un steering auto coincide con la tarea."""
    return terms_of(steering.name, steering.description, *steering.tags)


def _normalize(path: str) -> str:
    return path.replace("\\", "/").removeprefix("./")


@lru_cache(maxsize=256)
def _compile(pattern: str) -> tuple[tuple[Token, ...], ...]:
    return tuple(_tokenize(option) for option in _expand_braces(_normalize(pattern)))


def _expand_braces(pattern: str) -> list[str]:
    """Expande cada {a,b}; una llave sin cerrar es literal.

    El presupuesto se comprueba al producir cada alternativa: en cuanto se supera, se
    rechaza el patron sin seguir expandiendo (nada de recortes silenciosos).
    """
    expanded: list[str] = []
    _expand_into(pattern, expanded)
    return expanded


def _expand_into(pattern: str, expanded: list[str]) -> None:
    start = pattern.find("{")
    end = pattern.find("}", start + 1)
    if start < 0 or end < 0:
        if len(expanded) >= MAX_GLOB_ALTERNATIVES:
            raise GlobPatternError()
        expanded.append(pattern)
        return
    head, tail = pattern[:start], pattern[end + 1 :]
    for option in pattern[start + 1 : end].split(","):
        _expand_into(head + option + tail, expanded)


def _tokenize(pattern: str) -> tuple[Token, ...]:
    tokens: list[Token] = []
    index = 0
    while index < len(pattern):
        if pattern.startswith("**/", index):
            tokens.append((_DIRS, ""))
            index += 3
        elif pattern.startswith("**", index):
            tokens.append((_ANY, ""))
            index += 2
        else:
            char = pattern[index]
            kind = {"*": _SEGMENT, "?": _ONE}.get(char, _LITERAL)
            if not (kind == _SEGMENT and tokens and tokens[-1][0] == _SEGMENT):
                tokens.append((kind, char))
            index += 1
    return tuple(tokens)


# Estado del automata: (indice de token, dentro de un segmento de **/).
State = tuple[int, bool]
_OPTIONAL = frozenset({_SEGMENT, _ANY, _DIRS})


def _matches(tokens: tuple[Token, ...], path: str) -> bool:
    states = _closure(tokens, {(0, False)})
    for char in path:
        states = _closure(tokens, {nxt for state in states for nxt in _step(tokens, state, char)})
        if not states:
            return False
    return (len(tokens), False) in states


def _closure(tokens: tuple[Token, ...], states: set[State]) -> set[State]:
    pending = list(states)
    while pending:
        index, inside = pending.pop()
        if not inside and index < len(tokens) and tokens[index][0] in _OPTIONAL:
            following = (index + 1, False)
            if following not in states:
                states.add(following)
                pending.append(following)
    return states


def _step(tokens: tuple[Token, ...], state: State, char: str) -> list[State]:
    index, _ = state
    if index >= len(tokens):
        return []
    kind, literal = tokens[index]
    if kind == _DIRS:
        return [(index, char != "/")]
    if kind == _ANY:
        return [state]
    if kind == _SEGMENT:
        return [state] if char != "/" else []
    if kind == _ONE:
        return [(index + 1, False)] if char != "/" else []
    return [(index + 1, False)] if char == literal else []
