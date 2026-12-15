"""Engine de calculo de diff com arquivo real, contexto expansivel e word-diff."""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

from vdiff.models import DiffEvent, DiffSource

_HUNK_HEADER_RE = re.compile(
    r"^@@\s+-(\d+)(?:,(\d+))?\s+\+(\d+)(?:,(\d+))?\s+@@"
)
_TOKEN_RE = re.compile(r"\w+|\s+|[^\w\s]+")


class DiffLineKind(str, Enum):
    CONTEXT = "context"
    ADDED = "added"
    REMOVED = "removed"
    EMPTY = "empty"
    SEPARATOR = "separator"


@dataclass(slots=True)
class DiffRow:
    kind: DiffLineKind
    old_lineno: int | None = None
    new_lineno: int | None = None
    text: str = ""
    highlights: list[tuple[int, int]] = field(default_factory=list)
    collapsed_count: int = 0


@dataclass(slots=True)
class SideBySideRow:
    left_lineno: int | None = None
    left_text: str = ""
    left_kind: DiffLineKind = DiffLineKind.EMPTY
    left_highlights: list[tuple[int, int]] = field(default_factory=list)
    right_lineno: int | None = None
    right_text: str = ""
    right_kind: DiffLineKind = DiffLineKind.EMPTY
    right_highlights: list[tuple[int, int]] = field(default_factory=list)
    collapsed_count: int = 0


@dataclass(slots=True)
class ComputedDiff:
    file_path: str
    additions: int
    deletions: int
    unified_rows: list[DiffRow]
    side_by_side_rows: list[SideBySideRow]
    unified_hunk_indices: list[int]
    sbs_hunk_indices: list[int]
    has_full_file: bool
    total_old_lines: int
    total_new_lines: int


def _resolve_disk_path(file_path: str, workspace: str | None) -> Path | None:
    if not file_path:
        return None
    raw = Path(file_path)
    if raw.is_file():
        return raw
    if workspace:
        candidate = Path(workspace) / file_path
        if candidate.is_file():
            return candidate
    cwd_candidate = Path.cwd() / file_path
    if cwd_candidate.is_file():
        return cwd_candidate
    return None


def _read_text_safe(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        try:
            return path.read_text(encoding="latin-1")
        except OSError:
            return None
    except OSError:
        return None


def _split_lines(text: str) -> list[str]:
    if not text:
        return []
    return text.splitlines()


def _compute_word_highlights(
    old_line: str, new_line: str
) -> tuple[list[tuple[int, int]], list[tuple[int, int]]]:
    """Calcula intervalos (start, end) em caracteres para destacar diferencas por palavra."""
    old_tokens = list(_TOKEN_RE.finditer(old_line))
    new_tokens = list(_TOKEN_RE.finditer(new_line))
    old_strs = [m.group(0) for m in old_tokens]
    new_strs = [m.group(0) for m in new_tokens]

    matcher = difflib.SequenceMatcher(None, old_strs, new_strs, autojunk=False)
    old_hl: list[tuple[int, int]] = []
    new_hl: list[tuple[int, int]] = []

    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag in ("replace", "delete") and i1 < i2:
            start = old_tokens[i1].start()
            end = old_tokens[i2 - 1].end()
            old_hl.append((start, end))
        if tag in ("replace", "insert") and j1 < j2:
            start = new_tokens[j1].start()
            end = new_tokens[j2 - 1].end()
            new_hl.append((start, end))

    return old_hl, new_hl


@dataclass(slots=True)
class _ParsedHunk:
    old_start: int  # 1-based
    new_start: int  # 1-based
    lines: list[tuple[str, str]]  # (prefix: ' '|'+'|'-', text)


def _parse_unified_patch(raw_patch: str) -> list[_ParsedHunk]:
    """Parseia um unified diff (com ou sem headers @@) em lista de hunks."""
    hunks: list[_ParsedHunk] = []
    current: _ParsedHunk | None = None

    for raw_line in raw_patch.splitlines():
        if raw_line.startswith(("diff --git ", "index ", "--- ", "+++ ")):
            continue
        m = _HUNK_HEADER_RE.match(raw_line)
        if m:
            old_start = max(1, int(m.group(1)))
            new_start = max(1, int(m.group(3)))
            current = _ParsedHunk(old_start=old_start, new_start=new_start, lines=[])
            hunks.append(current)
            continue
        if raw_line.startswith("\\ No newline at end of file"):
            continue
        if raw_line.startswith(("+", "-", " ")):
            if current is None:
                current = _ParsedHunk(old_start=1, new_start=1, lines=[])
                hunks.append(current)
            current.lines.append((raw_line[0], raw_line[1:]))
        elif raw_line == "" and current is not None:
            current.lines.append((" ", ""))

    return [h for h in hunks if h.lines]


def _find_subsequence(
    haystack: list[str], needle: list[str], hint_index: int = 0
) -> int | None:
    """Encontra a posicao de needle em haystack mais proxima de hint_index."""
    if not needle:
        return max(0, min(hint_index, len(haystack)))
    n = len(needle)
    matches: list[int] = []
    for i in range(0, len(haystack) - n + 1):
        if haystack[i : i + n] == needle:
            matches.append(i)
    if not matches:
        # Tenta match ignorando espacos finais (muito comum em diffs escritos por LLM)
        needle_stripped = [line.rstrip() for line in needle]
        for i in range(0, len(haystack) - n + 1):
            if [line.rstrip() for line in haystack[i : i + n]] == needle_stripped:
                matches.append(i)
    if not matches:
        return None
    return min(matches, key=lambda idx: abs(idx - hint_index))


def apply_patch_to_text(base_text: str, raw_patch: str) -> tuple[str, str] | None:
    """Tenta aplicar um unified patch em memoria sobre base_text.

    Retorna (old_text, new_text) completos se conseguir casar os hunks no arquivo real,
    ou None se nao for possivel aplicar com seguranca.
    """
    hunks = _parse_unified_patch(raw_patch)
    if not hunks:
        return None

    base_lines = _split_lines(base_text)
    result_lines = list(base_lines)
    offset = 0

    for hunk in hunks:
        expected_old = [text for prefix, text in hunk.lines if prefix in (" ", "-")]
        replacement_new = [text for prefix, text in hunk.lines if prefix in (" ", "+")]
        hint = max(0, (hunk.old_start - 1) + offset)

        if not expected_old:
            # Insercao pura
            insert_at = max(0, min(hint, len(result_lines)))
            result_lines[insert_at:insert_at] = replacement_new
            offset += len(replacement_new)
            continue

        pos = _find_subsequence(result_lines, expected_old, hint_index=hint)
        if pos is None:
            return None

        result_lines[pos : pos + len(expected_old)] = replacement_new
        offset += len(replacement_new) - len(expected_old)

    return base_text, "\n".join(result_lines)


def _compute_from_full_texts(
    file_path: str,
    old_text: str,
    new_text: str,
    context_lines: int,
    full_file: bool,
) -> ComputedDiff:
    old_lines = _split_lines(old_text)
    new_lines = _split_lines(new_text)

    matcher = difflib.SequenceMatcher(None, old_lines, new_lines, autojunk=False)
    opcodes = matcher.get_opcodes()

    additions = 0
    deletions = 0
    unified_rows: list[DiffRow] = []
    sbs_rows: list[SideBySideRow] = []
    unified_hunks: list[int] = []
    sbs_hunks: list[int] = []

    if full_file:
        groups = [opcodes]
    else:
        groups = list(matcher.get_grouped_opcodes(n=max(0, context_lines)))
        if not groups and (old_lines or new_lines):
            # Arquivo sem alteracoes: mostra primeiras linhas de contexto
            preview = min(len(old_lines), max(1, context_lines * 2))
            groups = [[("equal", 0, preview, 0, preview)]]

    prev_old_end = 0
    for group_idx, group in enumerate(groups):
        first_old_start = group[0][1]
        if not full_file:
            if group_idx == 0 and first_old_start > 0:
                unified_rows.append(
                    DiffRow(
                        kind=DiffLineKind.SEPARATOR,
                        collapsed_count=first_old_start,
                        text=f"... {first_old_start} linhas anteriores ocultas (f para arquivo inteiro) ...",
                    )
                )
                sbs_rows.append(
                    SideBySideRow(
                        left_kind=DiffLineKind.SEPARATOR,
                        right_kind=DiffLineKind.SEPARATOR,
                        collapsed_count=first_old_start,
                        left_text=f"... {first_old_start} linhas ocultas ...",
                    )
                )
            elif group_idx > 0:
                skipped = first_old_start - prev_old_end
                if skipped > 0:
                    unified_rows.append(
                        DiffRow(
                            kind=DiffLineKind.SEPARATOR,
                            collapsed_count=skipped,
                            text=f"... {skipped} linhas ocultas (f para expandir) ...",
                        )
                    )
                    sbs_rows.append(
                        SideBySideRow(
                            left_kind=DiffLineKind.SEPARATOR,
                            right_kind=DiffLineKind.SEPARATOR,
                            collapsed_count=skipped,
                            left_text=f"... {skipped} linhas ocultas ...",
                        )
                    )

        for tag, i1, i2, j1, j2 in group:
            if tag == "equal":
                for offset_idx in range(i2 - i1):
                    line_text = old_lines[i1 + offset_idx]
                    old_no = i1 + offset_idx + 1
                    new_no = j1 + offset_idx + 1
                    unified_rows.append(
                        DiffRow(
                            kind=DiffLineKind.CONTEXT,
                            old_lineno=old_no,
                            new_lineno=new_no,
                            text=line_text,
                        )
                    )
                    sbs_rows.append(
                        SideBySideRow(
                            left_lineno=old_no,
                            left_text=line_text,
                            left_kind=DiffLineKind.CONTEXT,
                            right_lineno=new_no,
                            right_text=line_text,
                            right_kind=DiffLineKind.CONTEXT,
                        )
                    )
            elif tag == "delete":
                unified_hunks.append(len(unified_rows))
                sbs_hunks.append(len(sbs_rows))
                for idx in range(i1, i2):
                    deletions += 1
                    line_text = old_lines[idx]
                    unified_rows.append(
                        DiffRow(
                            kind=DiffLineKind.REMOVED,
                            old_lineno=idx + 1,
                            new_lineno=None,
                            text=line_text,
                        )
                    )
                    sbs_rows.append(
                        SideBySideRow(
                            left_lineno=idx + 1,
                            left_text=line_text,
                            left_kind=DiffLineKind.REMOVED,
                            right_kind=DiffLineKind.EMPTY,
                        )
                    )
            elif tag == "insert":
                unified_hunks.append(len(unified_rows))
                sbs_hunks.append(len(sbs_rows))
                for idx in range(j1, j2):
                    additions += 1
                    line_text = new_lines[idx]
                    unified_rows.append(
                        DiffRow(
                            kind=DiffLineKind.ADDED,
                            old_lineno=None,
                            new_lineno=idx + 1,
                            text=line_text,
                        )
                    )
                    sbs_rows.append(
                        SideBySideRow(
                            left_kind=DiffLineKind.EMPTY,
                            right_lineno=idx + 1,
                            right_text=line_text,
                            right_kind=DiffLineKind.ADDED,
                        )
                    )
            elif tag == "replace":
                unified_hunks.append(len(unified_rows))
                sbs_hunks.append(len(sbs_rows))
                old_chunk = old_lines[i1:i2]
                new_chunk = new_lines[j1:j2]
                pair_count = min(len(old_chunk), len(new_chunk))

                old_hls: list[list[tuple[int, int]]] = [[] for _ in old_chunk]
                new_hls: list[list[tuple[int, int]]] = [[] for _ in new_chunk]
                for k in range(pair_count):
                    o_hl, n_hl = _compute_word_highlights(old_chunk[k], new_chunk[k])
                    old_hls[k] = o_hl
                    new_hls[k] = n_hl

                for k, line_text in enumerate(old_chunk):
                    deletions += 1
                    unified_rows.append(
                        DiffRow(
                            kind=DiffLineKind.REMOVED,
                            old_lineno=i1 + k + 1,
                            new_lineno=None,
                            text=line_text,
                            highlights=old_hls[k],
                        )
                    )
                for k, line_text in enumerate(new_chunk):
                    additions += 1
                    unified_rows.append(
                        DiffRow(
                            kind=DiffLineKind.ADDED,
                            old_lineno=None,
                            new_lineno=j1 + k + 1,
                            text=line_text,
                            highlights=new_hls[k],
                        )
                    )

                max_chunk = max(len(old_chunk), len(new_chunk))
                for k in range(max_chunk):
                    has_left = k < len(old_chunk)
                    has_right = k < len(new_chunk)
                    sbs_rows.append(
                        SideBySideRow(
                            left_lineno=(i1 + k + 1) if has_left else None,
                            left_text=old_chunk[k] if has_left else "",
                            left_kind=DiffLineKind.REMOVED if has_left else DiffLineKind.EMPTY,
                            left_highlights=old_hls[k] if has_left else [],
                            right_lineno=(j1 + k + 1) if has_right else None,
                            right_text=new_chunk[k] if has_right else "",
                            right_kind=DiffLineKind.ADDED if has_right else DiffLineKind.EMPTY,
                            right_highlights=new_hls[k] if has_right else [],
                        )
                    )

        prev_old_end = group[-1][2]

    if not full_file and groups:
        remaining = len(old_lines) - prev_old_end
        if remaining > 0:
            unified_rows.append(
                DiffRow(
                    kind=DiffLineKind.SEPARATOR,
                    collapsed_count=remaining,
                    text=f"... {remaining} linhas posteriores ocultas (f para arquivo inteiro) ...",
                )
            )
            sbs_rows.append(
                SideBySideRow(
                    left_kind=DiffLineKind.SEPARATOR,
                    right_kind=DiffLineKind.SEPARATOR,
                    collapsed_count=remaining,
                    left_text=f"... {remaining} linhas ocultas ...",
                )
            )

    return ComputedDiff(
        file_path=file_path,
        additions=additions,
        deletions=deletions,
        unified_rows=unified_rows,
        side_by_side_rows=sbs_rows,
        unified_hunk_indices=unified_hunks,
        sbs_hunk_indices=sbs_hunks,
        has_full_file=True,
        total_old_lines=len(old_lines),
        total_new_lines=len(new_lines),
    )


def _compute_from_raw_patch(file_path: str, raw_patch: str) -> ComputedDiff:
    """Fallback quando nao ha arquivo local compativel: renderiza o patch direto."""
    hunks = _parse_unified_patch(raw_patch)
    unified_rows: list[DiffRow] = []
    sbs_rows: list[SideBySideRow] = []
    unified_hunks: list[int] = []
    sbs_hunks: list[int] = []
    additions = 0
    deletions = 0

    for idx, hunk in enumerate(hunks):
        if idx > 0:
            unified_rows.append(
                DiffRow(
                    kind=DiffLineKind.SEPARATOR,
                    text=f"... hunk na linha {hunk.old_start} ...",
                )
            )
            sbs_rows.append(
                SideBySideRow(
                    left_kind=DiffLineKind.SEPARATOR,
                    right_kind=DiffLineKind.SEPARATOR,
                    left_text=f"... hunk na linha {hunk.old_start} ...",
                )
            )

        old_no = hunk.old_start
        new_no = hunk.new_start
        hunk_marked = False

        # Agrupa blocos consecutivos de '-' e '+' para side-by-side e word-diff
        i = 0
        lines = hunk.lines
        while i < len(lines):
            prefix, text = lines[i]
            if prefix == " ":
                unified_rows.append(
                    DiffRow(
                        kind=DiffLineKind.CONTEXT,
                        old_lineno=old_no,
                        new_lineno=new_no,
                        text=text,
                    )
                )
                sbs_rows.append(
                    SideBySideRow(
                        left_lineno=old_no,
                        left_text=text,
                        left_kind=DiffLineKind.CONTEXT,
                        right_lineno=new_no,
                        right_text=text,
                        right_kind=DiffLineKind.CONTEXT,
                    )
                )
                old_no += 1
                new_no += 1
                i += 1
                continue

            if not hunk_marked:
                unified_hunks.append(len(unified_rows))
                sbs_hunks.append(len(sbs_rows))
                hunk_marked = True

            removed_block: list[tuple[int, str]] = []
            added_block: list[tuple[int, str]] = []
            while i < len(lines) and lines[i][0] == "-":
                removed_block.append((old_no, lines[i][1]))
                old_no += 1
                deletions += 1
                i += 1
            while i < len(lines) and lines[i][0] == "+":
                added_block.append((new_no, lines[i][1]))
                new_no += 1
                additions += 1
                i += 1

            pair_count = min(len(removed_block), len(added_block))
            rem_hls: list[list[tuple[int, int]]] = [[] for _ in removed_block]
            add_hls: list[list[tuple[int, int]]] = [[] for _ in added_block]
            for k in range(pair_count):
                o_hl, n_hl = _compute_word_highlights(
                    removed_block[k][1], added_block[k][1]
                )
                rem_hls[k] = o_hl
                add_hls[k] = n_hl

            for k, (lno, ltxt) in enumerate(removed_block):
                unified_rows.append(
                    DiffRow(
                        kind=DiffLineKind.REMOVED,
                        old_lineno=lno,
                        new_lineno=None,
                        text=ltxt,
                        highlights=rem_hls[k],
                    )
                )
            for k, (lno, ltxt) in enumerate(added_block):
                unified_rows.append(
                    DiffRow(
                        kind=DiffLineKind.ADDED,
                        old_lineno=None,
                        new_lineno=lno,
                        text=ltxt,
                        highlights=add_hls[k],
                    )
                )

            max_block = max(len(removed_block), len(added_block))
            for k in range(max_block):
                has_l = k < len(removed_block)
                has_r = k < len(added_block)
                sbs_rows.append(
                    SideBySideRow(
                        left_lineno=removed_block[k][0] if has_l else None,
                        left_text=removed_block[k][1] if has_l else "",
                        left_kind=DiffLineKind.REMOVED if has_l else DiffLineKind.EMPTY,
                        left_highlights=rem_hls[k] if has_l else [],
                        right_lineno=added_block[k][0] if has_r else None,
                        right_text=added_block[k][1] if has_r else "",
                        right_kind=DiffLineKind.ADDED if has_r else DiffLineKind.EMPTY,
                        right_highlights=add_hls[k] if has_r else [],
                    )
                )

    return ComputedDiff(
        file_path=file_path,
        additions=additions,
        deletions=deletions,
        unified_rows=unified_rows,
        side_by_side_rows=sbs_rows,
        unified_hunk_indices=unified_hunks,
        sbs_hunk_indices=sbs_hunks,
        has_full_file=False,
        total_old_lines=0,
        total_new_lines=0,
    )


def compute_diff(
    event: DiffEvent,
    context_lines: int = 12,
    full_file: bool = False,
) -> ComputedDiff:
    """Resolve o arquivo real (quando disponivel) e computa o diff completo."""
    old_text = event.old_content
    new_text = event.new_content

    # Caso 1: ambos os textos completos fornecidos
    if old_text is not None and new_text is not None:
        return _compute_from_full_texts(
            event.file_path, old_text, new_text, context_lines, full_file
        )

    disk_path = _resolve_disk_path(event.file_path, event.workspace)
    disk_text = _read_text_safe(disk_path) if disk_path else None

    # Caso 2: patch em unified diff (Markdown no chat ou git diff)
    if event.raw_patch:
        if disk_text is not None:
            applied = apply_patch_to_text(disk_text, event.raw_patch)
            if applied is not None:
                return _compute_from_full_texts(
                    event.file_path, applied[0], applied[1], context_lines, full_file
                )
        return _compute_from_raw_patch(event.file_path, event.raw_patch)

    # Caso 3: apenas new_content (ex.: write_file)
    if new_text is not None:
        base = disk_text if (disk_text is not None and event.source == DiffSource.PROPOSED) else ""
        return _compute_from_full_texts(
            event.file_path, base, new_text, context_lines, full_file
        )

    # Caso 4: apenas old_content (ex.: exclusao)
    if old_text is not None:
        return _compute_from_full_texts(
            event.file_path, old_text, "", context_lines, full_file
        )

    # Caso 5: arquivo existe no disco sem conteudo no evento
    if disk_text is not None:
        return _compute_from_full_texts(
            event.file_path, disk_text, disk_text, context_lines, full_file
        )

    return ComputedDiff(
        file_path=event.file_path,
        additions=0,
        deletions=0,
        unified_rows=[],
        side_by_side_rows=[],
        unified_hunk_indices=[],
        sbs_hunk_indices=[],
        has_full_file=False,
        total_old_lines=0,
        total_new_lines=0,
    )
