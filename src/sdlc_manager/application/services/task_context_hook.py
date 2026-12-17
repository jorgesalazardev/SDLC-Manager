"""Salida de get_task_context para hooks (SPEC-014, Requirement 4.4 y 5).

Texto breve en Markdown con las mismas piezas y el mismo orden de prioridad que el
JSON: reglas y gates primero. Nunca supera el presupuesto: si no cabe, se corta el
cuerpo con una marca, pero la linea final de advertencias y omitidos se reserva antes
de cortar para que no se pierda.
"""

from __future__ import annotations

from collections import Counter

from ..task_context_schemas import ProfileItem, TaskContext

# Kiro CLI V3 guarda en archivo la salida de un hook mayor a 3.000 caracteres (D-19).
HOOK_BUDGET = 2400
TRUNCATION_MARK = "\n[contexto recortado por presupuesto]\n"


def render_hook(context: TaskContext, budget: int = HOOK_BUDGET) -> str:
    body = "\n".join(_body_lines(context)) + "\n"
    tail = _tail(context)
    if len(body) + len(tail) <= budget:
        return body + tail
    room = budget - len(TRUNCATION_MARK) - len(tail)
    if room <= 0:
        # Presupuesto minimo: solo la marca y el resumen, cortados al limite.
        return (TRUNCATION_MARK.lstrip("\n") + tail)[:budget]
    return body[:room] + TRUNCATION_MARK + tail


def _body_lines(context: TaskContext) -> list[str]:
    lines = [f"# Contexto SDLC: fase {context.phase}"]
    lines += _section(
        "Reglas",
        [
            f"- [{item.action.upper()}] {item.id} {item.name}: {item.description}"
            for item in context.rules
        ],
    )
    lines += _section(
        "Gates", [_gate_line(item.code, item.required, item.checks) for item in context.gates]
    )
    lines += _profile_lines(context.profile)
    lines += _section(
        "Steerings", [f"### {item.title}\n{item.body.strip()}" for item in context.steerings]
    )
    lines += _section(
        "Practicas", [f"- {item.title}: {item.intervention_message}" for item in context.practices]
    )
    lines += _section(
        "Experiencias", [f"- {item.title}: {item.lesson_learned}" for item in context.experiences]
    )
    # Solo nombre y descripcion: el cuerpo del skill (prompt) va en --format json.
    lines += _section("Skills", [f"- {item.id}: {item.description}" for item in context.skills])
    return lines


def _tail(context: TaskContext) -> str:
    """Resumen corto que siempre se conserva: codigos de advertencia y omitidos."""
    lines: list[str] = []
    if context.warnings:
        counts = Counter(f"{item.code} ({item.piece})" for item in context.warnings)
        lines.append("Advertencias: " + "; ".join(_counted(key, n) for key, n in counts.items()))
    if context.omitted:
        lines.append(f"Omitidos por presupuesto: {len(context.omitted)} (detalle en --format json)")
    return "".join(f"{line}\n" for line in lines)


def _counted(key: str, count: int) -> str:
    if count == 1:
        return key
    return f"{key} x{count}"


def _profile_lines(profile: ProfileItem | None) -> list[str]:
    if profile is None:
        return []
    stack = [profile.language, *profile.frameworks]
    stack += [value for value in (profile.build, profile.ci, profile.cloud) if value]
    lines = [f"\n## Perfil: {profile.name}", "- Stack: " + ", ".join(stack)]
    lines += [f"- Preferencia: {item}" for item in profile.preferences]
    lines += [f"- A evitar: {item}" for item in profile.avoid]
    return lines


def _gate_line(code: str, required: bool, checks: tuple[str, ...]) -> str:
    label = "obligatorio" if required else "opcional"
    return f"- {code} ({label}): {', '.join(checks)}"


def _section(title: str, items: list[str]) -> list[str]:
    if not items:
        return []
    return [f"\n## {title}", *items]
