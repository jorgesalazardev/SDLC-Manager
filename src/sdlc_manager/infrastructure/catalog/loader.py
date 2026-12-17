"""Carga y validacion del catalogo por ambito (SPEC-013, Requirement 4 y 5).

Carga en dos fases (D-41): primero lee solo los catalog.yaml de todas las raices y
valida que declaren un unico ambito; solo entonces abre perfiles, steerings y skills.
Asi una mezcla de ambitos se rechaza sin haber leido contenido de ninguna raiz.

Solo lee archivos dentro de cada raiz: rechaza rutas que salgan de ella, incluidos
enlaces simbolicos. Los errores se reportan por archivo con codigo, ruta relativa a la
raiz y campo; nunca con rutas absolutas.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ValidationError
from pydantic_core import ErrorDetails

from ...domain.catalog import (
    FILE_MATCH_PATTERN,
    PROFILE_PIECE,
    SKILL_PIECE,
    STEERING_PIECE,
    Catalog,
    CatalogManifest,
    Realm,
    Skill,
    StackProfile,
    Steering,
    origin_key,
)
from ...domain.errors import ErrorCode, SdlcError
from ...engines.steering_selector import GlobPatternError, validate_glob

MAX_FILE_BYTES = 64 * 1024
MANIFEST_FILE = "catalog.yaml"
PROFILES_DIR = "profiles"
STEERINGS_DIR = "steerings"
SKILLS_DIR = "skills"
SKILL_FILE = "SKILL.md"
SCRIPTS_DIR = "scripts"
FRONT_MATTER_DELIMITER = "---"
# Campos que calcula el cargador y no pueden venir del front matter.
BODY_FIELD = "body"
RESERVED_FIELDS = frozenset({BODY_FIELD, "has_scripts"})
UNREADABLE = "UNREADABLE"
ID_FIELDS = frozenset({"id", "name", "organization_id"})
_ID_ERROR_TYPES = frozenset({"string_pattern_mismatch", "string_too_long"})
_MAX_REPORTED_ERRORS = 10


@dataclass(frozen=True, slots=True)
class CatalogFileError:
    """Error de un archivo del catalogo. path es relativa a su raiz (root, base 1)."""

    code: str
    path: str
    field: str | None = None
    root: int = 1
    detail: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "root": self.root,
            "path": self.path,
            "field": self.field,
            "detail": self.detail,
        }

    def describe(self) -> str:
        text = f"{self.code} {self.path}"
        if self.field:
            text += f" [{self.field}]"
        return text


class CatalogLoadError(SdlcError):
    """El catalogo no cumple el contrato; agrupa todos los errores encontrados."""

    def __init__(self, errors: Iterable[CatalogFileError]) -> None:
        self.errors = tuple(errors)
        shown = "; ".join(item.describe() for item in self.errors[:_MAX_REPORTED_ERRORS])
        remaining = len(self.errors) - _MAX_REPORTED_ERRORS
        if remaining > 0:
            shown += f"; y {remaining} error(es) mas"
        super().__init__(ErrorCode.CATALOG_INVALID, f"Catalogo invalido: {shown}")


class CatalogRealmMixedError(SdlcError):
    def __init__(self) -> None:
        super().__init__(
            ErrorCode.CATALOG_REALM_MIXED,
            "Las raices del catalogo declaran ambitos distintos (kind u organization_id)",
        )


class _FileProblem(Exception):
    def __init__(self, code: str, field: str | None = None, detail: str | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.field = field
        self.detail = detail


@dataclass(slots=True)
class _RootContent:
    manifest: CatalogManifest
    profiles: dict[str, StackProfile] = field(default_factory=dict)
    steerings: dict[str, Steering] = field(default_factory=dict)
    skills: dict[str, Skill] = field(default_factory=dict)


class CatalogLoader:
    """Lee una o varias raices de un mismo ambito y devuelve un Catalog inmutable."""

    def __init__(self, paths: list[Path]) -> None:
        self.paths = paths

    def load(self) -> Catalog:
        if not self.paths:
            return Catalog()
        readers, manifests = self._read_manifests()
        # Fase 2: todos los manifiestos son validos y del mismo ambito.
        contents = [
            reader.read_content(manifest)
            for reader, manifest in zip(readers, manifests, strict=True)
        ]
        _raise_errors(readers)
        return _merge(contents)

    def load_realm(self) -> Realm | None:
        """Solo la fase 1: el ambito declarado, sin abrir contenido. None sin raices."""
        if not self.paths:
            return None
        _, manifests = self._read_manifests()
        return manifests[0].realm

    def _read_manifests(self) -> tuple[list[_RootReader], list[CatalogManifest]]:
        """Fase 1: lee solo catalog.yaml de cada raiz y valida el ambito."""
        readers = [_RootReader(path, index) for index, path in enumerate(self.paths, start=1)]
        parsed = [reader.read_manifest() for reader in readers]
        manifests = [item for item in parsed if item is not None]
        # La mezcla se informa aunque otra raiz tenga errores: es el fallo mas grave.
        if len({manifest.realm for manifest in manifests}) > 1:
            raise CatalogRealmMixedError()
        _raise_errors(readers)
        return readers, manifests


def _raise_errors(readers: Iterable[_RootReader]) -> None:
    errors = [error for reader in readers for error in reader.errors]
    if errors:
        raise CatalogLoadError(errors)


class _RootReader:
    def __init__(self, path: Path, index: int) -> None:
        resolved = _safe_resolve(path.expanduser())
        self.resolvable = resolved is not None
        self.root = resolved or path
        self.index = index
        self.errors: list[CatalogFileError] = []

    def read_manifest(self) -> CatalogManifest | None:
        """Fase 1: solo catalog.yaml. Una raiz inexistente falla; no hay alternativas."""
        if not self.resolvable or not self.root.is_dir():
            self._report(_FileProblem("ROOT_NOT_FOUND"), ".")
            return None
        return self._parse(self.root / MANIFEST_FILE, self._build_manifest)

    def read_content(self, manifest: CatalogManifest) -> _RootContent:
        """Fase 2: perfiles, steerings y skills, ya validado el ambito."""
        profiles = self._parse_all(self._files(PROFILES_DIR, "*.yaml"), self._build_profile)
        steerings = self._parse_all(self._files(STEERINGS_DIR, "*.md"), self._build_steering)
        skills = self._parse_all(self._skill_files(), self._build_skill)
        return _RootContent(
            manifest,
            {item.id: item for item in profiles},
            {item.id: item for item in steerings},
            {item.name: item for item in skills},
        )

    # Lectura segura -------------------------------------------------------------------

    def _relative(self, path: Path) -> str:
        # Todas las rutas se construyen desde la raiz resuelta o desde subcarpetas
        # ya comprobadas dentro de ella.
        return path.relative_to(self.root).as_posix()

    def _inside_root(self, path: Path) -> Path:
        resolved = _safe_resolve(path)
        if resolved is None:
            raise _FileProblem(UNREADABLE)
        if not resolved.is_relative_to(self.root):
            raise _FileProblem("OUTSIDE_ROOT")
        return resolved

    def _read_text(self, path: Path) -> str:
        if not path.exists() and not path.is_symlink():
            raise _FileProblem("FILE_MISSING")
        resolved = self._inside_root(path)
        if not resolved.is_file():
            raise _FileProblem("NOT_A_FILE")
        try:
            with resolved.open("rb") as handle:
                data = handle.read(MAX_FILE_BYTES + 1)
        except OSError as error:
            raise _FileProblem(UNREADABLE) from error
        if len(data) > MAX_FILE_BYTES:
            raise _FileProblem("FILE_TOO_LARGE", detail=f"maximo {MAX_FILE_BYTES} bytes")
        try:
            return data.decode("utf-8").removeprefix("\ufeff")
        except UnicodeDecodeError as error:
            raise _FileProblem("INVALID_ENCODING", detail="se espera UTF-8") from error

    def _directory_entries(self, directory_name: str) -> list[Path]:
        """Entradas de una subcarpeta del catalogo; [] si no existe."""
        directory = self.root / directory_name
        if not directory.exists() and not directory.is_symlink():
            return []
        try:
            resolved = self._inside_root(directory)
            if not resolved.is_dir():
                raise _FileProblem("NOT_A_DIRECTORY")
            return sorted(resolved.iterdir())
        except OSError:
            self._report(_FileProblem(UNREADABLE), directory_name)
        except _FileProblem as problem:
            self._report(problem, directory_name)
        return []

    def _files(self, directory_name: str, suffix_pattern: str) -> list[Path]:
        suffix = suffix_pattern.removeprefix("*")
        return [
            path
            for path in self._directory_entries(directory_name)
            if path.name.endswith(suffix) and not path.is_dir()
        ]

    def _skill_files(self) -> list[Path]:
        files: list[Path] = []
        for entry in self._directory_entries(SKILLS_DIR):
            if entry.is_dir():
                files.append(entry / SKILL_FILE)
            elif not entry.name.startswith("."):
                self._report(_FileProblem("NOT_A_DIRECTORY"), self._relative(entry))
        return files

    # Validacion -------------------------------------------------------------------------

    def _parse[ItemT: BaseModel](
        self, path: Path, builder: Callable[[Path, str], ItemT]
    ) -> ItemT | None:
        relative = self._relative(path)
        try:
            return builder(path, self._read_text(path))
        except _FileProblem as problem:
            self._report(problem, relative)
        except ValidationError as error:
            for detail in error.errors(include_url=False, include_input=False):
                self._report(_validation_problem(detail), relative)
        return None

    def _parse_all[ItemT: BaseModel](
        self, paths: Iterable[Path], builder: Callable[[Path, str], ItemT]
    ) -> list[ItemT]:
        parsed = (self._parse(path, builder) for path in paths)
        return [item for item in parsed if item is not None]

    def _report(self, problem: _FileProblem, relative: str) -> None:
        self.errors.append(
            CatalogFileError(problem.code, relative, problem.field, self.index, problem.detail)
        )

    @staticmethod
    def _build_manifest(_: Path, text: str) -> CatalogManifest:
        return CatalogManifest.model_validate(_yaml_mapping(text))

    @staticmethod
    def _build_profile(path: Path, text: str) -> StackProfile:
        profile = StackProfile.model_validate(_yaml_mapping(text))
        _expect_same(profile.id, path.stem, "id")
        return profile

    @staticmethod
    def _build_steering(path: Path, text: str) -> Steering:
        front, body = _split_front_matter(text)
        steering = Steering.model_validate({**front, BODY_FIELD: body})
        _expect_same(steering.id, path.stem, "id")
        for pattern in steering.file_match_pattern:
            try:
                validate_glob(pattern)
            except GlobPatternError as error:
                raise _FileProblem("INVALID_PATTERN", FILE_MATCH_PATTERN, str(error)) from error
        return steering

    @staticmethod
    def _build_skill(path: Path, text: str) -> Skill:
        front, body = _split_front_matter(text)
        has_scripts = (path.parent / SCRIPTS_DIR).is_dir()
        skill = Skill.model_validate({**front, BODY_FIELD: body, "has_scripts": has_scripts})
        _expect_same(skill.name, path.parent.name, "name")
        return skill


def _safe_resolve(path: Path) -> Path | None:
    """Resuelve enlaces; None si hay un bucle o un error del sistema de archivos."""
    try:
        # resolve(strict=True) falla con un bucle de enlaces en 3.12 (RuntimeError) y en
        # 3.14 (OSError); sin strict, 3.14 devuelve la ruta del bucle sin error.
        path.resolve(strict=True)
    except FileNotFoundError:
        # Enlace roto o ruta inexistente: no es un bucle; se informa mas adelante.
        pass
    except (OSError, RuntimeError):
        return None
    return path.resolve()


_MERGE_TAG = "tag:yaml.org,2002:merge"


def _load_unique_yaml(text: str) -> Any:
    """yaml.safe_load que rechaza claves repetidas en cualquier mapa, tambien anidado.

    La especificacion YAML exige claves unicas; PyYAML se queda con la ultima, lo que
    permitiria declarar dos veces campos de gobernanza como status o kind.
    """
    # Los metodos del compositor de PyYAML no tienen tipos.
    loader: Any = yaml.SafeLoader(text)
    try:
        node = loader.get_single_node()
        if node is None:
            return None
        _check_unique_keys(node, "", set())
        return loader.construct_document(node)
    finally:
        loader.dispose()


def _check_unique_keys(node: yaml.Node, path: str, visited: set[int]) -> None:
    # visited: un alias apunta al mismo nodo; se revisa una sola vez (sin explosion).
    if id(node) in visited:
        return
    visited.add(id(node))
    if isinstance(node, yaml.SequenceNode):
        for index, item in enumerate(node.value):
            _check_unique_keys(item, f"{path}[{index}]", visited)
    elif isinstance(node, yaml.MappingNode):
        _check_mapping_keys(node, path, visited)


def _check_mapping_keys(node: yaml.MappingNode, path: str, visited: set[int]) -> None:
    seen: set[tuple[str, str]] = set()
    for key_node, value_node in node.value:
        child = path
        # Las claves de combinacion (<<) tambien deben ser unicas en el mapa.
        if isinstance(key_node, yaml.ScalarNode):
            child = _child_path(path, key_node)
            identity = (key_node.tag, key_node.value)
            if identity in seen:
                raise _FileProblem("DUPLICATE_KEY", child, "clave repetida")
            seen.add(identity)
        _check_unique_keys(value_node, child, visited)


def _child_path(path: str, key_node: yaml.ScalarNode) -> str:
    """Ruta legible de una clave: a.b para claves normales y a.<< para combinaciones."""
    name = "<<" if key_node.tag == _MERGE_TAG else str(key_node.value)
    if not path:
        return name
    return f"{path}.{name}"


def _yaml_mapping(text: str) -> dict[str, Any]:
    try:
        data = _load_unique_yaml(text)
    except yaml.YAMLError as error:
        raise _FileProblem("INVALID_YAML") from error
    if not isinstance(data, dict):
        raise _FileProblem("INVALID_YAML", detail="se espera un objeto")
    return data


def _split_front_matter(text: str) -> tuple[dict[str, Any], str]:
    """Separa el front matter YAML del cuerpo. El cuerpo es texto: no se interpola."""
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].strip() != FRONT_MATTER_DELIMITER:
        raise _FileProblem("FRONT_MATTER_MISSING")
    for index in range(1, len(lines)):
        if lines[index].strip() == FRONT_MATTER_DELIMITER:
            front = _yaml_mapping("".join(lines[1:index]))
            reserved = sorted(RESERVED_FIELDS & front.keys())
            if reserved:
                raise _FileProblem("UNKNOWN_FIELD", field=reserved[0])
            return front, "".join(lines[index + 1 :]).lstrip("\n")
    raise _FileProblem("FRONT_MATTER_UNTERMINATED")


def _expect_same(value: str, expected: str, field_name: str) -> None:
    if value != expected:
        raise _FileProblem("NAME_MISMATCH", field_name, "debe coincidir con el archivo")


def _validation_problem(detail: ErrorDetails) -> _FileProblem:
    location = ".".join(str(part) for part in detail["loc"]) or None
    kind = detail["type"]
    if kind == "extra_forbidden":
        return _FileProblem("UNKNOWN_FIELD", location)
    if kind == "missing":
        return _FileProblem("MISSING_FIELD", location)
    if kind in _ID_ERROR_TYPES and detail["loc"][-1] in ID_FIELDS:
        return _FileProblem("INVALID_ID", location, "solo [a-z0-9-], maximo 64")
    message = str(detail.get("ctx", {}).get("error", "")) if kind == "value_error" else ""
    return _FileProblem("INVALID_FIELD", location, message or None)


def _merge(contents: list[_RootContent]) -> Catalog:
    # El ambito ya se valido en la fase 1: todas las raices declaran el mismo.
    errors: list[CatalogFileError] = []
    profiles: dict[str, StackProfile] = {}
    steerings: dict[str, Steering] = {}
    skills: dict[str, Skill] = {}
    for index, content in enumerate(contents, start=1):
        _add_unique(profiles, content.profiles, PROFILES_DIR + "/{}.yaml", index, errors)
        _add_unique(steerings, content.steerings, STEERINGS_DIR + "/{}.md", index, errors)
        _add_unique(skills, content.skills, SKILLS_DIR + "/{}/" + SKILL_FILE, index, errors)
    if errors:
        raise CatalogLoadError(errors)
    return Catalog(
        realm=contents[0].manifest.realm,
        catalog_ids=tuple(content.manifest.id for content in contents),
        profiles=profiles,
        steerings=steerings,
        skills=skills,
        origins=_origins(contents),
    )


def _origins(contents: list[_RootContent]) -> dict[str, str]:
    # Solo se llama sin duplicados: cada elemento tiene un unico catalogo de origen.
    origins: dict[str, str] = {}
    for content in contents:
        for piece, items in (
            (PROFILE_PIECE, content.profiles),
            (STEERING_PIECE, content.steerings),
            (SKILL_PIECE, content.skills),
        ):
            origins.update({origin_key(piece, key): content.manifest.id for key in items})
    return origins


def _add_unique[ItemT: BaseModel](
    target: dict[str, ItemT],
    items: Mapping[str, ItemT],
    path_template: str,
    root: int,
    errors: list[CatalogFileError],
) -> None:
    for key, item in items.items():
        if key in target:
            errors.append(CatalogFileError("DUPLICATE_ID", path_template.format(key), None, root))
        else:
            target[key] = item
