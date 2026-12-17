"""Primitivas de escritura segura de la exportacion nativa (SPEC-015, tarea 1)."""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path

import pytest

from sdlc_manager.domain.errors import ErrorCode
from sdlc_manager.infrastructure.export import primitives
from sdlc_manager.infrastructure.export.primitives import (
    BLOCK_END,
    BLOCK_START,
    HOOK_LABEL,
    MAX_EXISTING_BYTES,
    ExportConflictError,
    HooksJson,
    ManagedContentError,
    MarkdownBlock,
    UnsafePathError,
    WholeFile,
    atomic_write,
    backup,
    canonical_hooks,
    confine,
    fingerprint,
    prune_empty_parents,
    read_existing,
    safe_relative,
)

HOOKS_FIELD = "hooks"
COMMAND = "command"
SKILLS = "skills"
UTF8 = "utf-8"
NEW = "nuevo"

NOTE = "notas.md"
USER_TEXT = "# Proyecto\n\nTexto del usuario.\n"
BODY = "regla administrada"
OURS = {HOOKS_FIELD: [{"type": COMMAND, COMMAND: "x", "statusMessage": HOOK_LABEL}]}
THEIRS = {HOOKS_FIELD: [{"type": COMMAND, COMMAND: "propio"}]}
SESSION = "SessionStart"


@pytest.mark.parametrize("relative", ["a.md", "steering/x.md", ".kiro/skills/a-b/SKILL.md"])
def test_safe_relative_accepts_normalized_paths(relative: str) -> None:
    assert safe_relative(relative).as_posix() == relative


@pytest.mark.parametrize(
    "relative", ["", ".", "/etc/passwd", "a/../b", "a/./b", "a//b", "..", "a b/c", "a/\u00f1"]
)
def test_safe_relative_rejects_unsafe_paths(relative: str) -> None:
    with pytest.raises(UnsafePathError) as error:
        safe_relative(relative)
    assert error.value.code is ErrorCode.UNSAFE_PATH


def test_confine_rejects_symlinked_directory_and_file(tmp_path: Path) -> None:
    outside = tmp_path / "fuera"
    outside.mkdir()
    root = tmp_path / "raiz"
    root.mkdir()
    (root / "steering").symlink_to(outside, target_is_directory=True)
    (root / "roto.md").symlink_to(tmp_path / "no-existe.md")
    with pytest.raises(UnsafePathError, match="enlace simbolico"):
        confine(root, "steering/x.md")
    with pytest.raises(UnsafePathError):
        confine(root, "roto.md")
    assert confine(root, "otro/x.md") == root / "otro" / "x.md"


def test_read_existing_variants(tmp_path: Path) -> None:
    assert read_existing(tmp_path / "nada.md", "nada.md") is None
    (tmp_path / "dir").mkdir()
    with pytest.raises(UnsafePathError, match="archivo regular"):
        read_existing(tmp_path / "dir", "dir")
    big = tmp_path / "big.md"
    big.write_bytes(b"a" * (MAX_EXISTING_BYTES + 1))
    with pytest.raises(ExportConflictError, match="TOO_LARGE"):
        read_existing(big, "big.md")
    binary = tmp_path / "bin.md"
    binary.write_bytes(b"\xff\xfe")
    with pytest.raises(ExportConflictError, match="INVALID_ENCODING"):
        read_existing(binary, "bin.md")


def test_atomic_write_creates_parents_and_keeps_mode(tmp_path: Path) -> None:
    path = tmp_path / "a" / "b" / NOTE
    atomic_write(path, "uno\n")
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    os.chmod(path, 0o600)
    atomic_write(path, "dos\r\n")
    assert path.read_bytes() == b"dos\r\n"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_atomic_write_removes_temporary_on_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def failing_replace(*_: object, **kwargs: object) -> None:
        raise OSError("disco lleno")

    monkeypatch.setattr(primitives.os, "replace", failing_replace)
    with pytest.raises(OSError, match="disco lleno"):
        atomic_write(tmp_path / NOTE, "x")
    assert list(tmp_path.iterdir()) == []


def test_backup_and_prune(tmp_path: Path) -> None:
    root = tmp_path / "raiz"
    source = root / SKILLS / "a" / "SKILL.md"
    source.parent.mkdir(parents=True)
    source.write_text("contenido", encoding=UTF8)
    (root / SKILLS / "otro.txt").write_text("queda", encoding=UTF8)
    backup(source, root / "respaldo", "skills/a/SKILL.md")
    assert (root / "respaldo" / SKILLS / "a" / "SKILL.md").read_text(encoding=UTF8) == ("contenido")
    source.unlink()
    prune_empty_parents(source, root)
    assert not (root / SKILLS / "a").exists()
    assert (root / SKILLS).is_dir()
    lone = root / "solo" / NOTE
    lone.parent.mkdir()
    prune_empty_parents(lone, root)
    assert not (root / "solo").exists()
    assert root.is_dir()


def test_whole_file_format() -> None:
    managed = WholeFile()
    assert managed.extract(None) is None
    assert managed.extract("x") == "x"
    assert managed.merge("viejo", NEW) == NEW
    assert managed.strip("x") == ""


def test_markdown_block_roundtrip_preserves_user_content() -> None:
    managed = MarkdownBlock()
    assert managed.extract(None) is None
    assert managed.extract(USER_TEXT) is None
    created = managed.merge(None, BODY)
    assert created == f"{BLOCK_START}\n{BODY}\n{BLOCK_END}\n"
    assert managed.strip(created) == ""
    merged = managed.merge(USER_TEXT, BODY)
    assert merged.startswith(USER_TEXT.rstrip("\n"))
    assert managed.extract(merged) == BODY
    assert managed.merge(merged, BODY) == merged
    assert managed.strip(merged) == USER_TEXT
    assert managed.strip(USER_TEXT) == USER_TEXT


def test_markdown_block_replaces_in_place_and_keeps_text_after() -> None:
    managed = MarkdownBlock()
    text = f"antes\n\n{BLOCK_START}\nviejo\n{BLOCK_END}\n\ndespues\n"
    updated = managed.merge(text, NEW)
    assert updated == f"antes\n\n{BLOCK_START}\nnuevo\n{BLOCK_END}\n\ndespues\n"
    assert managed.strip(updated) == "antes\n\ndespues\n"
    assert managed.strip(f"{BLOCK_START}\nx\n{BLOCK_END}\ndespues") == "despues"


@pytest.mark.parametrize(
    "text",
    [
        f"{BLOCK_START}\nsin fin",
        f"sin inicio\n{BLOCK_END}",
        f"{BLOCK_END}\n{BLOCK_START}",
        f"{BLOCK_START}{BLOCK_END}{BLOCK_START}{BLOCK_END}",
    ],
)
def test_markdown_block_rejects_broken_markers(text: str) -> None:
    target = MarkdownBlock()
    with pytest.raises(ManagedContentError):
        target.extract(text)


def test_hooks_json_merge_extract_and_strip() -> None:
    managed = HooksJson()
    payload = canonical_hooks({SESSION: [OURS]})
    assert managed.extract(None) is None
    assert managed.extract("  ") is None
    foreign = json.dumps({HOOKS_FIELD: {SESSION: [THEIRS], "Stop": []}, "otro": 1})
    assert managed.extract(foreign) is None
    merged = managed.merge(foreign, payload)
    data = json.loads(merged)
    assert data["otro"] == 1
    assert data[HOOKS_FIELD]["Stop"] == []
    assert data[HOOKS_FIELD][SESSION] == [THEIRS, OURS]
    assert managed.extract(merged) == payload
    assert managed.merge(merged, payload) == merged
    restored = json.loads(managed.strip(merged))
    assert restored == json.loads(foreign)


def test_hooks_json_strip_drops_empty_document() -> None:
    managed = HooksJson()
    merged = managed.merge(None, canonical_hooks({SESSION: [OURS]}))
    assert managed.strip(merged) == ""
    only_ours_with_key = json.dumps({HOOKS_FIELD: {SESSION: [OURS]}, "version": 1})
    assert json.loads(managed.strip(only_ours_with_key)) == {"version": 1}


@pytest.mark.parametrize(
    "text",
    ["{no json", "[]", json.dumps({HOOKS_FIELD: []}), json.dumps({HOOKS_FIELD: {SESSION: {}}})],
)
def test_hooks_json_rejects_invalid_documents(text: str) -> None:
    target = HooksJson()
    with pytest.raises(ManagedContentError):
        target.extract(text)


def test_conflict_error_lists_at_most_ten_paths() -> None:
    error = ExportConflictError([f"p{index} (MODIFIED)" for index in range(12)])
    assert error.code is ErrorCode.EXPORT_CONFLICT
    assert "12 conflicto(s)" in error.message
    assert "y 2 mas" in error.message
    assert "p11" not in error.message
    assert len(error.details) == 12


def test_fingerprint_is_sha256() -> None:
    assert fingerprint("") == "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
