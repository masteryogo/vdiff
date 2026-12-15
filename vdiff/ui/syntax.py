"""Syntax highlighting estilo VS Code Dark+ combinado com word-level diff."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pygments import lex
from pygments.lexer import Lexer
from pygments.lexers import TextLexer, get_lexer_for_filename
from pygments.token import (
    Comment,
    Keyword,
    Literal,
    Name,
    Number,
    Operator,
    Punctuation,
    String,
    Token,
)
from pygments.util import ClassNotFound
from rich.style import Style
from rich.text import Text

from vdiff.diff_engine import DiffLineKind

# Paleta VS Code Dark+
BG_EDITOR = "#1e1e1e"
BG_ADDED = "#1b3322"
BG_ADDED_WORD = "#2d6a3e"
BG_REMOVED = "#3a1d20"
BG_REMOVED_WORD = "#7a2a30"
BG_EMPTY = "#252526"
BG_SEPARATOR = "#25252c"

FG_DEFAULT = "#d4d4d4"
FG_GUTTER = "#858585"
FG_GUTTER_ADDED = "#73c991"
FG_GUTTER_REMOVED = "#f14c4c"
FG_SEPARATOR = "#75beff"

_TOKEN_COLORS: list[tuple[object, str]] = [
    (Comment, "#6a9955"),
    (String, "#ce9178"),
    (Number, "#b5cea8"),
    (Keyword.Type, "#4ec9b0"),
    (Keyword.Namespace, "#c586c0"),
    (Keyword, "#569cd6"),
    (Name.Class, "#4ec9b0"),
    (Name.Function, "#dcdcaa"),
    (Name.Decorator, "#dcdcaa"),
    (Name.Builtin, "#4ec9b0"),
    (Name.Attribute, "#9cdcfe"),
    (Name.Tag, "#569cd6"),
    (Name.Variable, "#9cdcfe"),
    (Operator.Word, "#569cd6"),
    (Operator, "#d4d4d4"),
    (Punctuation, "#d4d4d4"),
    (Literal, "#b5cea8"),
]


@lru_cache(maxsize=64)
def get_lexer_for_path(file_path: str) -> Lexer:
    name = Path(file_path).name if file_path else ""
    if not name:
        return TextLexer(stripnl=False)
    try:
        return get_lexer_for_filename(name, stripnl=False)
    except ClassNotFound:
        return TextLexer(stripnl=False)


def _token_color(tok_type: object) -> str:
    for parent, color in _TOKEN_COLORS:
        if tok_type in parent or tok_type == parent:  # type: ignore[operator]
            return color
    return FG_DEFAULT


def _bg_for_kind(kind: DiffLineKind) -> tuple[str, str | None]:
    if kind == DiffLineKind.ADDED:
        return BG_ADDED, BG_ADDED_WORD
    if kind == DiffLineKind.REMOVED:
        return BG_REMOVED, BG_REMOVED_WORD
    if kind == DiffLineKind.EMPTY:
        return BG_EMPTY, None
    return BG_EDITOR, None


def render_code_line(
    code: str,
    lexer: Lexer,
    kind: DiffLineKind,
    highlights: list[tuple[int, int]] | None = None,
    width: int | None = None,
    truncate: bool = True,
) -> Text:
    """Renderiza uma linha de codigo com syntax VS Code Dark+ e word-diff."""
    base_bg, word_bg = _bg_for_kind(kind)
    text = Text(no_wrap=True)

    # Normaliza tabs para 4 espacos para manter alinhamento em side-by-side
    expanded = code.replace("\t", "    ")

    if expanded:
        for tok_type, tok_value in lex(expanded, lexer):
            cleaned = tok_value.rstrip("\r\n")
            if not cleaned:
                continue
            fg = _token_color(tok_type)
            style = Style(color=fg, bgcolor=base_bg)
            if tok_type in Comment:  # type: ignore[operator]
                style = Style(color=fg, bgcolor=base_bg, italic=True)
            text.append(cleaned, style=style)

    # Aplica word-level highlight sobre os caracteres alterados (ajustando tabs)
    if highlights and word_bg and code:
        # Mapeia offsets do texto original para o texto com tabs expandidos
        tab_offsets = _build_tab_map(code)
        for start, end in highlights:
            s_idx = tab_offsets[min(start, len(code))]
            e_idx = tab_offsets[min(end, len(code))]
            if e_idx > s_idx:
                text.stylize(Style(bgcolor=word_bg, bold=True), s_idx, e_idx)

    if width is not None:
        cur_len = len(text)
        if truncate and cur_len > width:
            text.truncate(max(1, width), overflow="ellipsis")
        elif cur_len < width:
            text.append(" " * (width - cur_len), style=Style(bgcolor=base_bg))

    return text


def _build_tab_map(raw: str) -> list[int]:
    """Retorna lista de tamanho len(raw)+1 mapeando indice original -> indice com tabs=4."""
    mapping = [0]
    acc = 0
    for ch in raw:
        acc += 4 if ch == "\t" else 1
        mapping.append(acc)
    return mapping
