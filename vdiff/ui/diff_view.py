"""Widget principal de renderizacao de diff (Unified e Side-by-Side)."""

from __future__ import annotations

from rich.style import Style
from rich.text import Text
from textual.app import ComposeResult
from textual.containers import ScrollableContainer
from textual.widgets import Static

from vdiff.diff_engine import ComputedDiff, DiffLineKind
from vdiff.ui.syntax import (
    BG_ADDED,
    BG_EDITOR,
    BG_EMPTY,
    BG_REMOVED,
    BG_SEPARATOR,
    FG_GUTTER,
    FG_GUTTER_ADDED,
    FG_GUTTER_REMOVED,
    FG_SEPARATOR,
    get_lexer_for_path,
    render_code_line,
)


class DiffCodeView(ScrollableContainer):
    """Painel rolavel que renderiza o diff com numeracao real e syntax highlighting."""

    def __init__(self, **kwargs: object) -> None:
        super().__init__(id="diff-container", **kwargs)
        self._computed: ComputedDiff | None = None
        self._side_by_side: bool = False
        self._current_hunk: int = 0

    def compose(self) -> ComposeResult:
        yield Static(self._empty_placeholder(), id="empty-state")
        content = Static("", id="diff-content")
        content.display = False
        yield content

    @staticmethod
    def _empty_placeholder() -> Text:
        t = Text(justify="center")
        t.append("vdiff — Aguardando diffs dos code agents...\n\n", style="bold #569cd6")
        t.append(
            "Deixe este painel aberto ao lado do seu agente (Antigravity, Claude Code ou Codex).\n\n",
            style="#cccccc",
        )
        t.append("Configurar hooks automaticamente:\n", style="bold #dcdcaa")
        t.append("  vdiff install antigravity\n", style="#9cdcfe")
        t.append("  vdiff install claude\n\n", style="#9cdcfe")
        t.append("Ou monitorar um repositorio Git (Codex / qualquer CLI):\n", style="bold #dcdcaa")
        t.append("  vdiff --watch .\n", style="#9cdcfe")
        return t

    def show_diff(
        self,
        computed: ComputedDiff,
        *,
        side_by_side: bool = False,
        jump_first_hunk: bool = True,
    ) -> None:
        self._computed = computed
        self._side_by_side = side_by_side
        self._current_hunk = 0

        empty_widget = self.query_one("#empty-state", Static)
        content_widget = self.query_one("#diff-content", Static)
        empty_widget.display = False
        content_widget.display = True

        rendered = self._render_diff(computed, side_by_side)
        content_widget.update(rendered)

        if jump_first_hunk:
            self.call_after_refresh(self._scroll_to_first_hunk)

    def clear_diff(self) -> None:
        self._computed = None
        self._current_hunk = 0
        self.query_one("#empty-state", Static).display = True
        content_widget = self.query_one("#diff-content", Static)
        content_widget.update("")
        content_widget.display = False

    def set_mode(self, side_by_side: bool) -> None:
        if self._side_by_side == side_by_side:
            return
        self._side_by_side = side_by_side
        if self._computed is not None:
            self.show_diff(self._computed, side_by_side=side_by_side, jump_first_hunk=False)

    def on_resize(self) -> None:
        if self._computed is not None and self._side_by_side:
            rendered = self._render_diff(self._computed, side_by_side=True)
            self.query_one("#diff-content", Static).update(rendered)

    def next_hunk(self) -> tuple[int, int]:
        hunks = self._active_hunks()
        if not hunks:
            return (0, 0)
        self._current_hunk = (self._current_hunk + 1) % len(hunks)
        self._scroll_to_line(hunks[self._current_hunk])
        return (self._current_hunk + 1, len(hunks))

    def prev_hunk(self) -> tuple[int, int]:
        hunks = self._active_hunks()
        if not hunks:
            return (0, 0)
        self._current_hunk = (self._current_hunk - 1) % len(hunks)
        self._scroll_to_line(hunks[self._current_hunk])
        return (self._current_hunk + 1, len(hunks))

    def _active_hunks(self) -> list[int]:
        if self._computed is None:
            return []
        return (
            self._computed.sbs_hunk_indices
            if self._side_by_side
            else self._computed.unified_hunk_indices
        )

    def _scroll_to_first_hunk(self) -> None:
        hunks = self._active_hunks()
        if hunks:
            self._scroll_to_line(hunks[0])
        else:
            self.scroll_to(y=0, animate=False)

    def _scroll_to_line(self, line_index: int) -> None:
        target_y = max(0, line_index - 3)
        self.scroll_to(y=target_y, animate=False)

    def _render_diff(self, computed: ComputedDiff, side_by_side: bool) -> Text:
        if side_by_side:
            return self._render_side_by_side(computed)
        return self._render_unified(computed)

    def _render_unified(self, computed: ComputedDiff) -> Text:
        lexer = get_lexer_for_path(computed.file_path)
        max_line = max(computed.total_old_lines, computed.total_new_lines, 99)
        num_w = max(4, len(str(max_line)))
        viewport_w = max(60, (self.size.width or 100) - 2)
        gutter_w = num_w * 2 + 5  # " 123  124 | "
        code_w = max(30, viewport_w - gutter_w)

        output = Text(no_wrap=True)
        for idx, row in enumerate(computed.unified_rows):
            if idx > 0:
                output.append("\n")

            if row.kind == DiffLineKind.SEPARATOR:
                sep_text = f" {' ' * (num_w * 2)} {row.text} "
                if len(sep_text) < viewport_w:
                    sep_text += " " * (viewport_w - len(sep_text))
                output.append(
                    sep_text,
                    style=Style(color=FG_SEPARATOR, bgcolor=BG_SEPARATOR, italic=True),
                )
                continue

            old_s = f"{row.old_lineno:>{num_w}}" if row.old_lineno is not None else " " * num_w
            new_s = f"{row.new_lineno:>{num_w}}" if row.new_lineno is not None else " " * num_w

            if row.kind == DiffLineKind.ADDED:
                bg = BG_ADDED
                gutter_fg = FG_GUTTER_ADDED
                gutter_bar = "▎"
            elif row.kind == DiffLineKind.REMOVED:
                bg = BG_REMOVED
                gutter_fg = FG_GUTTER_REMOVED
                gutter_bar = "▎"
            else:
                bg = BG_EDITOR
                gutter_fg = FG_GUTTER
                gutter_bar = " "

            output.append(f"{old_s} {new_s} ", style=Style(color=gutter_fg, bgcolor=bg))
            output.append(f"{gutter_bar} ", style=Style(color=gutter_fg, bgcolor=bg))
            code_seg = render_code_line(
                row.text,
                lexer,
                row.kind,
                highlights=row.highlights,
                width=code_w,
                truncate=False,
            )
            output.append_text(code_seg)

        return output

    def _render_side_by_side(self, computed: ComputedDiff) -> Text:
        lexer = get_lexer_for_path(computed.file_path)
        max_line = max(computed.total_old_lines, computed.total_new_lines, 99)
        num_w = max(4, len(str(max_line)))
        viewport_w = max(70, (self.size.width or 120) - 2)
        half_w = max(30, (viewport_w - 3) // 2)
        code_w = max(16, half_w - (num_w + 3))

        output = Text(no_wrap=True)
        for idx, row in enumerate(computed.side_by_side_rows):
            if idx > 0:
                output.append("\n")

            if row.left_kind == DiffLineKind.SEPARATOR:
                sep = f"  {row.left_text}  "
                if len(sep) < viewport_w:
                    sep += " " * (viewport_w - len(sep))
                output.append(
                    sep,
                    style=Style(color=FG_SEPARATOR, bgcolor=BG_SEPARATOR, italic=True),
                )
                continue

            # Lado esquerdo (Antes)
            l_no = f"{row.left_lineno:>{num_w}}" if row.left_lineno is not None else " " * num_w
            l_bg = (
                BG_REMOVED
                if row.left_kind == DiffLineKind.REMOVED
                else (BG_EMPTY if row.left_kind == DiffLineKind.EMPTY else BG_EDITOR)
            )
            l_fg = FG_GUTTER_REMOVED if row.left_kind == DiffLineKind.REMOVED else FG_GUTTER
            l_bar = "▎" if row.left_kind == DiffLineKind.REMOVED else " "
            output.append(f"{l_no} ", style=Style(color=l_fg, bgcolor=l_bg))
            output.append(f"{l_bar} ", style=Style(color=l_fg, bgcolor=l_bg))
            output.append_text(
                render_code_line(
                    row.left_text,
                    lexer,
                    row.left_kind,
                    highlights=row.left_highlights,
                    width=code_w,
                )
            )

            # Divisoria central
            output.append(" │ ", style=Style(color="#3c3c3c", bgcolor=BG_EDITOR))

            # Lado direito (Depois)
            r_no = f"{row.right_lineno:>{num_w}}" if row.right_lineno is not None else " " * num_w
            r_bg = (
                BG_ADDED
                if row.right_kind == DiffLineKind.ADDED
                else (BG_EMPTY if row.right_kind == DiffLineKind.EMPTY else BG_EDITOR)
            )
            r_fg = FG_GUTTER_ADDED if row.right_kind == DiffLineKind.ADDED else FG_GUTTER
            r_bar = "▎" if row.right_kind == DiffLineKind.ADDED else " "
            output.append(f"{r_no} ", style=Style(color=r_fg, bgcolor=r_bg))
            output.append(f"{r_bar} ", style=Style(color=r_fg, bgcolor=r_bg))
            output.append_text(
                render_code_line(
                    row.right_text,
                    lexer,
                    row.right_kind,
                    highlights=row.right_highlights,
                    width=code_w,
                )
            )

        return output
