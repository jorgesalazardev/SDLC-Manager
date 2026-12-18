from __future__ import annotations

from enum import StrEnum


class ErrorCode(StrEnum):
    """Codigos estables que el cliente MCP puede interpretar."""

    INVALID_ARGUMENT = "INVALID_ARGUMENT"
    PROJECT_NOT_FOUND = "PROJECT_NOT_FOUND"
    STORY_NOT_FOUND = "STORY_NOT_FOUND"
    WORKFLOW_NOT_FOUND = "WORKFLOW_NOT_FOUND"
    POLICY_LOAD_ERROR = "POLICY_LOAD_ERROR"
    POLICY_EVALUATION_ERROR = "POLICY_EVALUATION_ERROR"
    CATALOG_INVALID = "CATALOG_INVALID"
    CATALOG_REALM_MIXED = "CATALOG_REALM_MIXED"
    CATALOG_NOT_FOUND = "CATALOG_NOT_FOUND"
    STORAGE_REALM_MISMATCH = "STORAGE_REALM_MISMATCH"
    # SPEC-015: exportacion nativa.
    REALM_MISMATCH = "REALM_MISMATCH"
    EXPORT_CONFLICT = "EXPORT_CONFLICT"
    UNSAFE_PATH = "UNSAFE_PATH"
    INTERNAL_ERROR = "INTERNAL_ERROR"


class SdlcError(ValueError):
    """Error esperado de dominio con codigo estable y mensaje seguro para el cliente.

    Conserva `ValueError` como base para no romper los `except ValueError` existentes.
    """

    def __init__(self, code: ErrorCode, message: str, retryable: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable
