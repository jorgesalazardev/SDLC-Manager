"""Recursos MCP de solo lectura del catalogo (SPEC-013, Requirement 6).

El catalogo ya esta validado y en memoria: leer un recurso nunca toca el sistema de
archivos ni revela rutas. Solo se sirve contenido aprobado del ambito activo.
"""

from __future__ import annotations

import json
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ResourceNotFoundError
from mcp.server.mcpserver.resources import TextResource

from ..domain.catalog import Catalog
from ..domain.errors import ErrorCode
from .errors import error_json

CATALOG_URI = "sdlc://catalog"
PROFILE_URI = "sdlc://profiles/{id}"
STEERING_URI = "sdlc://steerings/{id}"
JSON_MIME = "application/json"
JSON_MODE = "json"


def register_catalog_resources(server: MCPServer, catalog: Catalog) -> None:
    server.add_resource(
        TextResource(
            uri=CATALOG_URI,
            name="catalog",
            title="Catalogo de SDLC Manager",
            description="Indice del ambito activo: perfiles, steerings y skills aprobados.",
            mime_type=JSON_MIME,
            text=_to_json(catalog_index(catalog)),
        )
    )
    for profile in catalog.approved_profiles():
        server.add_resource(
            _concrete(PROFILE_URI, profile.id, profile.name, profile_json(catalog, profile.id))
        )
    for steering in catalog.approved_steerings():
        server.add_resource(
            _concrete(
                STEERING_URI, steering.id, steering.title, steering_json(catalog, steering.id)
            )
        )

    @server.resource(PROFILE_URI, name="profile", title="Perfil de stack", mime_type=JSON_MIME)
    def read_profile(id: str) -> str:
        return profile_json(catalog, id)

    @server.resource(STEERING_URI, name="steering", title="Steering", mime_type=JSON_MIME)
    def read_steering(id: str) -> str:
        return steering_json(catalog, id)


def profile_json(catalog: Catalog, profile_id: str) -> str:
    profile = catalog.approved_profile(profile_id)
    if profile is None:
        raise _not_found("Perfil", profile_id)
    return _to_json(profile.model_dump(mode=JSON_MODE))


def steering_json(catalog: Catalog, steering_id: str) -> str:
    steering = catalog.approved_steering(steering_id)
    if steering is None:
        raise _not_found("Steering", steering_id)
    return _to_json(steering.model_dump(mode=JSON_MODE, by_alias=True))


def catalog_index(catalog: Catalog) -> dict[str, Any]:
    realm = catalog.realm
    return {
        "realm": realm.model_dump(mode=JSON_MODE) if realm else None,
        "catalogs": list(catalog.catalog_ids),
        "profiles": [
            {
                "id": item.id,
                "name": item.name,
                "version": item.version,
                "uri": PROFILE_URI.format(id=item.id),
            }
            for item in catalog.approved_profiles()
        ],
        "steerings": [
            {
                "id": item.id,
                "title": item.title,
                "inclusion": item.inclusion.value,
                "description": item.description,
                "uri": STEERING_URI.format(id=item.id),
            }
            for item in catalog.approved_steerings()
        ],
        "skills": [
            {"name": item.name, "description": item.description, "has_scripts": item.has_scripts}
            for item in catalog.approved_skills()
        ],
    }


def _concrete(template: str, item_id: str, title: str, text: str) -> TextResource:
    return TextResource(
        uri=template.format(id=item_id),
        name=item_id,
        title=title,
        mime_type=JSON_MIME,
        text=text,
    )


def _not_found(kind: str, item_id: str) -> ResourceNotFoundError:
    # Mismo contrato que D-10 dentro del mensaje del error de protocolo; sin rutas.
    message = f"{kind} no encontrado en el catalogo activo: {item_id}"
    return ResourceNotFoundError(error_json(ErrorCode.CATALOG_NOT_FOUND, message))


def _to_json(value: dict[str, Any]) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)
