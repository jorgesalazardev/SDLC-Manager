"""Un prompt MCP por skill aprobado (SPEC-013, Requirement 6.2).

El cuerpo del skill es texto: no se ejecuta ni se interpola. task y files se agregan
al final como secciones aparte. Los scripts de un skill nunca se ejecutan aqui.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Annotated

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.prompts import Prompt
from pydantic import Field

from ..domain.catalog import Catalog, Skill

TASK_DESCRIPTION = "Tarea actual (opcional)"
FILES_DESCRIPTION = "Archivos relevantes, uno por linea (opcional)"


def register_skill_prompts(server: MCPServer, catalog: Catalog) -> None:
    for skill in catalog.approved_skills():
        server.add_prompt(
            Prompt.from_function(_renderer(skill), name=skill.name, description=skill.description)
        )


def render_skill(skill: Skill, task: str = "", files: str = "") -> str:
    sections = [skill.body.rstrip()]
    if task.strip():
        sections.append("## Tarea\n\n" + task.strip())
    if files.strip():
        sections.append("## Archivos\n\n" + files.strip())
    return "\n\n".join(sections) + "\n"


def _renderer(skill: Skill) -> Callable[..., str]:
    def render(
        task: Annotated[str, Field(description=TASK_DESCRIPTION)] = "",
        files: Annotated[str, Field(description=FILES_DESCRIPTION)] = "",
    ) -> str:
        return render_skill(skill, task, files)

    return render
