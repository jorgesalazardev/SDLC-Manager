from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import PurePosixPath
from types import MappingProxyType
from typing import Annotated, Final, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    PlainSerializer,
    Strict,
    StringConstraints,
    model_validator,
)

# Requirement 5.2: identificadores de perfiles, steerings y catalogos.
CatalogId = Annotated[str, StringConstraints(pattern=r"^[a-z0-9-]{1,64}$")]
# Requirement 3.1 y estandar Agent Skills: minusculas, numeros y guiones, sin guion al
# inicio, al final ni repetido; maximo 64 caracteres.
SkillName = Annotated[str, StringConstraints(max_length=64, pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")]
ShortText = Annotated[str, StringConstraints(min_length=1, max_length=200)]
Version = Annotated[str, StringConstraints(min_length=1, max_length=40)]
Description = Annotated[str, StringConstraints(min_length=1, max_length=1024)]

STATUS_METADATA_KEY = "status"
# Identidad de almacenamiento de una ejecucion sin catalogo (D-42): nunca es personal.
NO_CATALOG_IDENTITY: Final = "sin-catalogo"
FILE_MATCH_PATTERN = "fileMatchPattern"
# Piezas del catalogo; nombran el origen de cada elemento (Catalog.origin).
PROFILE_PIECE: Final = "profile"
STEERING_PIECE: Final = "steering"
SKILL_PIECE: Final = "skill"
AFTER: Final = "after"


class RealmKind(StrEnum):
    PERSONAL = "personal"
    ORGANIZATION = "organization"


class ItemStatus(StrEnum):
    DRAFT = "draft"
    APPROVED = "approved"
    REJECTED = "rejected"


class InclusionMode(StrEnum):
    """Modos de inclusion de steerings con la semantica de Kiro (ADR 0014)."""

    ALWAYS = "always"
    FILE_MATCH = "fileMatch"
    MANUAL = "manual"
    AUTO = "auto"


def _check_realm(kind: RealmKind, organization_id: str | None) -> None:
    if kind is RealmKind.ORGANIZATION and not organization_id:
        raise ValueError("organization_id es obligatorio para kind organization")
    if kind is RealmKind.PERSONAL and organization_id:
        raise ValueError("organization_id solo aplica a kind organization")


# Los YAML traen texto: los enums aceptan su valor aunque el modelo sea estricto.
KindField = Annotated[RealmKind, Strict(False)]
StatusField = Annotated[ItemStatus, Strict(False)]
InclusionField = Annotated[InclusionMode, Strict(False)]
# Colecciones inmutables: el YAML trae listas y se guardan como tuplas; los elementos
# siguen siendo estrictos (texto, no numeros).
TextItems = Annotated[tuple[ShortText, ...], Strict(False)]
DescriptionItems = Annotated[tuple[Description, ...], Strict(False)]
IdItems = Annotated[tuple[CatalogId, ...], Strict(False)]


def _freeze_mapping(value: dict[str, str]) -> Mapping[str, str]:
    return MappingProxyType(dict(value))


# Mapa de texto de solo lectura (p. ej. Skill.metadata); se serializa como objeto.
FrozenTextMap = Annotated[
    dict[str, str],
    AfterValidator(_freeze_mapping),
    PlainSerializer(dict, return_type=dict[str, str]),
]


class _CatalogModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class Realm(_CatalogModel):
    """Ambito de un catalogo: personal u organizacion (ADR 0015)."""

    kind: KindField
    organization_id: CatalogId | None = None

    @model_validator(mode=AFTER)
    def _organization_requires_id(self) -> Self:
        _check_realm(self.kind, self.organization_id)
        return self

    @property
    def identity(self) -> str:
        """Identidad estable del ambito: personal u organization/<id> (D-39)."""
        if self.kind is RealmKind.ORGANIZATION:
            return f"{self.kind.value}/{self.organization_id}"
        return self.kind.value

    @property
    def storage_dir(self) -> PurePosixPath:
        """Subcarpeta de datos del ambito: personal/ u organization/<id>/."""
        return PurePosixPath(self.identity)


def storage_identity(realm: Realm | None) -> str:
    """Identidad que marca la base de datos; sin catalogo es sin-catalogo (D-42)."""
    return realm.identity if realm is not None else NO_CATALOG_IDENTITY


class CatalogManifest(_CatalogModel):
    """Contenido de catalog.yaml."""

    id: CatalogId
    kind: KindField
    organization_id: CatalogId | None = None
    version: Version

    @model_validator(mode=AFTER)
    def _valid_realm(self) -> Self:
        _check_realm(self.kind, self.organization_id)
        return self

    @property
    def realm(self) -> Realm:
        return Realm(kind=self.kind, organization_id=self.organization_id)


class Language(_CatalogModel):
    name: ShortText
    version: Version | None = None


class StackProfile(_CatalogModel):
    """Perfil de stack del proyecto (Requirement 1)."""

    id: CatalogId
    name: ShortText
    version: Version
    status: StatusField
    language: Language
    frameworks: TextItems = ()
    build: ShortText | None = None
    testing: TextItems = ()
    ci: ShortText | None = None
    cloud: ShortText | None = None
    preferences: DescriptionItems = ()
    avoid: DescriptionItems = ()


class AppliesTo(_CatalogModel):
    """Filtro propio de SDLC Manager; una lista vacia no restringe."""

    profiles: IdItems = ()
    phases: TextItems = ()


class Steering(_CatalogModel):
    """Regla en Markdown con modo de inclusion (Requirement 2)."""

    id: CatalogId
    title: ShortText
    version: Version
    status: StatusField
    inclusion: InclusionField
    file_match_pattern: TextItems = Field(default=(), alias="fileMatchPattern")
    name: ShortText | None = None
    description: Description | None = None
    applies_to: AppliesTo = Field(default_factory=AppliesTo)
    tags: TextItems = ()
    body: str

    @model_validator(mode="before")
    @classmethod
    def _pattern_as_list(cls, data: object) -> object:
        # Kiro acepta un patron o una lista de patrones.
        if isinstance(data, dict) and isinstance(data.get(FILE_MATCH_PATTERN), str):
            return {**data, FILE_MATCH_PATTERN: [data[FILE_MATCH_PATTERN]]}
        return data

    @model_validator(mode=AFTER)
    def _mode_requirements(self) -> Self:
        if self.inclusion is InclusionMode.AUTO and not (self.name and self.description):
            raise ValueError("inclusion auto exige name y description")
        if self.inclusion is InclusionMode.FILE_MATCH and not self.file_match_pattern:
            raise ValueError("inclusion fileMatch exige fileMatchPattern")
        return self


class Skill(_CatalogModel):
    """Skill en formato Agent Skills: solo front matter estandar (Requirement 3).

    El estado de revision se lee de metadata.status (campo estandar de metadatos).
    Sin valor, el skill se carga pero no se publica: solo approved se publica (D-33).
    """

    name: SkillName
    description: Description
    license: ShortText | None = None
    compatibility: Annotated[str, StringConstraints(min_length=1, max_length=500)] | None = None
    # validate_default: tambien el valor por defecto queda de solo lectura.
    metadata: FrozenTextMap = Field(default_factory=dict, validate_default=True)
    allowed_tools: str | None = Field(default=None, alias="allowed-tools")
    body: str
    has_scripts: bool = False

    @model_validator(mode=AFTER)
    def _valid_status(self) -> Self:
        raw = self.metadata.get(STATUS_METADATA_KEY)
        if raw is not None and raw not in {item.value for item in ItemStatus}:
            raise ValueError("metadata.status debe ser draft, approved o rejected")
        return self

    @property
    def status(self) -> ItemStatus | None:
        """Estado declarado; None si el skill no declara metadata.status."""
        raw = self.metadata.get(STATUS_METADATA_KEY)
        return ItemStatus(raw) if raw is not None else None


@dataclass(frozen=True, slots=True)
class Catalog:
    """Catalogo de un solo ambito, ya validado. Sin raices configuradas, realm es None.

    Inmutable de verdad: los indices son mappings de solo lectura (copias) y cada
    elemento guarda sus colecciones como tuplas o mappings de solo lectura.
    """

    realm: Realm | None = None
    catalog_ids: tuple[str, ...] = ()
    profiles: Mapping[str, StackProfile] = field(default_factory=dict)
    steerings: Mapping[str, Steering] = field(default_factory=dict)
    skills: Mapping[str, Skill] = field(default_factory=dict)
    # Catalogo de origen de cada elemento: "<pieza>:<id>" -> id del catalog.yaml.
    origins: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        # Copia y envuelve: quien construyo el catalogo no puede alterarlo despues.
        object.__setattr__(self, "catalog_ids", tuple(self.catalog_ids))
        for name in ("profiles", "steerings", "skills", "origins"):
            object.__setattr__(self, name, MappingProxyType(dict(getattr(self, name))))

    def approved_profiles(self) -> list[StackProfile]:
        return [item for item in self.profiles.values() if item.status is ItemStatus.APPROVED]

    def approved_steerings(self) -> list[Steering]:
        return [item for item in self.steerings.values() if item.status is ItemStatus.APPROVED]

    def approved_skills(self) -> list[Skill]:
        return [item for item in self.skills.values() if item.status is ItemStatus.APPROVED]

    def approved_profile(self, profile_id: str) -> StackProfile | None:
        profile = self.profiles.get(profile_id)
        return profile if profile and profile.status is ItemStatus.APPROVED else None

    def approved_steering(self, steering_id: str) -> Steering | None:
        steering = self.steerings.get(steering_id)
        return steering if steering and steering.status is ItemStatus.APPROVED else None

    def origin(self, piece: str, key: str) -> str | None:
        """Id del catalogo que declara el elemento (piece: profile, steering o skill)."""
        return self.origins.get(origin_key(piece, key))


def origin_key(piece: str, key: str) -> str:
    return f"{piece}:{key}"
