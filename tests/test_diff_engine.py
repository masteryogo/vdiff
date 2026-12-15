"""Testes da engine de diff com arquivo real, contexto expansivel e word-diff."""

from __future__ import annotations

from pathlib import Path

from vdiff.diff_engine import DiffLineKind, apply_patch_to_text, compute_diff
from vdiff.models import AgentType, DiffEvent, DiffSource


def test_compute_diff_full_file_vs_context() -> None:
    old_lines = [f"line_{i} = {i}" for i in range(1, 51)]
    new_lines = list(old_lines)
    new_lines[24] = "line_25 = 999"  # linha 25 (1-based)

    event = DiffEvent(
        file_path="demo.py",
        old_content="\n".join(old_lines),
        new_content="\n".join(new_lines),
    )

    ctx_diff = compute_diff(event, context_lines=5, full_file=False)
    assert ctx_diff.additions == 1
    assert ctx_diff.deletions == 1
    assert ctx_diff.has_full_file is True
    assert any(r.kind == DiffLineKind.SEPARATOR for r in ctx_diff.unified_rows)

    removed = [r for r in ctx_diff.unified_rows if r.kind == DiffLineKind.REMOVED]
    added = [r for r in ctx_diff.unified_rows if r.kind == DiffLineKind.ADDED]
    assert len(removed) == 1 and removed[0].old_lineno == 25
    assert len(added) == 1 and added[0].new_lineno == 25
    # Word-level diff deve destacar "25" vs "999"
    assert removed[0].highlights
    assert added[0].highlights

    full_diff = compute_diff(event, context_lines=5, full_file=True)
    assert not any(r.kind == DiffLineKind.SEPARATOR for r in full_diff.unified_rows)
    assert len(full_diff.unified_rows) == 51  # 49 iguais + 1 removida + 1 adicionada


def test_apply_patch_to_disk_file_even_with_wrong_llm_line_numbers(tmp_path: Path) -> None:
    target = tmp_path / "calc.py"
    lines = [f"x_{i} = {i}" for i in range(1, 31)]
    target.write_text("\n".join(lines), encoding="utf-8")

    # LLM erra o numero de linha no header (diz @@ -1,3 +1,3 @@ mas o trecho esta na linha 20)
    raw_patch = "\n".join(
        [
            "@@ -1,3 +1,3 @@",
            " x_19 = 19",
            "-x_20 = 20",
            "+x_20 = 2000",
            " x_21 = 21",
        ]
    )
    event = DiffEvent(
        file_path="calc.py",
        workspace=str(tmp_path),
        agent=AgentType.ANTIGRAVITY,
        source=DiffSource.PROPOSED,
        raw_patch=raw_patch,
    )

    computed = compute_diff(event, context_lines=3, full_file=False)
    assert computed.has_full_file is True
    assert computed.additions == 1
    assert computed.deletions == 1

    removed = [r for r in computed.unified_rows if r.kind == DiffLineKind.REMOVED]
    added = [r for r in computed.unified_rows if r.kind == DiffLineKind.ADDED]
    # Numeracao real do disco (linha 20), nao a linha 1 errada do header!
    assert removed[0].old_lineno == 20
    assert added[0].new_lineno == 20


def test_apply_patch_fallback_when_file_missing() -> None:
    raw_patch = "\n".join(
        [
            "@@ -10,3 +10,3 @@",
            " a = 1",
            "-b = 2",
            "+b = 3",
            " c = 4",
        ]
    )
    event = DiffEvent(
        file_path="nao_existe_em_lugar_nenhum.py",
        source=DiffSource.PROPOSED,
        raw_patch=raw_patch,
    )
    computed = compute_diff(event)
    assert computed.has_full_file is False
    assert computed.additions == 1
    assert computed.deletions == 1
    removed = [r for r in computed.unified_rows if r.kind == DiffLineKind.REMOVED]
    assert removed[0].old_lineno == 11


def test_apply_patch_to_text_returns_none_when_unmatched() -> None:
    res = apply_patch_to_text("alpha\nbeta\n", "@@ -1,1 +1,1 @@\n-gamma\n+delta\n")
    assert res is None
