"""Aplicacao Textual principal do vdiff (TUI estilo VS Code)."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Callable

from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal
from textual.widgets import Button, Static

from vdiff.diff_engine import ComputedDiff, compute_diff
from vdiff.models import DiffEvent, DiffSource
from vdiff.server import DEFAULT_HOST, LocalDiffServer, get_default_port
from vdiff.ui.diff_view import DiffCodeView
from vdiff.ui.sidebar import DiffSidebar, resolve_workspace_info


_FOOTER_ACTIONS: list[tuple[str, str, str]] = [
    ("^b", "Sidebar", "toggle_sidebar"),
    (",", "-Side", "shrink_sidebar"),
    (".", "+Side", "expand_sidebar"),
    ("v", "Unified/Split", "toggle_view_mode"),
    ("f", "Arquivo", "toggle_full_file"),
    ("n", "Hunk+", "next_hunk"),
    ("p", "Hunk-", "prev_hunk"),
    ("[", "Diff-", "prev_diff"),
    ("]", "Diff+", "next_diff"),
    ("c", "Limpar", "clear_history"),
    ("q", "Sair", "quit"),
]


class VDiffApp(App[None]):
    """TUI Diff Viewer estilo VS Code para code agents."""

    TITLE = "vdiff"
    CSS_PATH = "styles.tcss"

    BINDINGS = [
        Binding("ctrl+b", "toggle_sidebar", "Sidebar", show=True),
        Binding("comma", "shrink_sidebar", "-Sidebar", show=True),
        Binding("full_stop", "expand_sidebar", "+Sidebar", show=True),
        Binding("ctrl+left", "shrink_sidebar", "-Sidebar", show=False),
        Binding("ctrl+right", "expand_sidebar", "+Sidebar", show=False),
        Binding("v", "toggle_view_mode", "Unified/Split", show=True),
        Binding("f", "toggle_full_file", "Arquivo inteiro", show=True),
        Binding("n", "next_hunk", "Prox hunk", show=True),
        Binding("p", "prev_hunk", "Hunk ant", show=True),
        Binding("plus", "more_context", "+Contexto", show=False),
        Binding("equals_sign", "more_context", "+Contexto", show=False),
        Binding("minus", "less_context", "-Contexto", show=False),
        Binding("left_square_bracket", "prev_diff", "Diff ant", show=True),
        Binding("right_square_bracket", "next_diff", "Prox diff", show=True),
        Binding("c", "clear_history", "Limpar", show=True),
        Binding("q", "quit", "Sair", show=True),
    ]

    def __init__(
        self,
        *,
        host: str = DEFAULT_HOST,
        port: int | None = None,
        start_server: bool = True,
        side_by_side: bool = False,
        context_lines: int = 12,
        watch_factory: Callable[[Callable[[DiffEvent], None]], asyncio.Task[None]] | None = None,
    ) -> None:
        super().__init__()
        self._host = host
        self._port = port if port is not None else get_default_port()
        self._start_server = start_server
        self._side_by_side = side_by_side
        self._full_file = False
        self._context_lines = context_lines
        self._sidebar_width = 34
        self._watch_factory = watch_factory

        self._server: LocalDiffServer | None = None
        self._watch_task: asyncio.Task[None] | None = None
        self._events: list[DiffEvent] = []
        self._events_by_id: dict[str, DiffEvent] = {}
        self._active_event_id: str | None = None
        self._active_computed: ComputedDiff | None = None

    @property
    def bound_port(self) -> int:
        if self._server is not None:
            return self._server.bound_port
        return self._port

    def compose(self) -> ComposeResult:
        with Horizontal(id="topbar"):
            yield Button("◀", id="btn-toggle-sidebar")
            yield Static("vdiff — nenhum diff aberto", id="topbar-file")
            yield Static("", id="topbar-meta")
        with Horizontal(id="main-body"):
            yield DiffSidebar(id="sidebar")
            yield DiffCodeView()
        with Horizontal(id="statusbar"):
            yield Static("", id="status-left")
            yield Static("", id="status-right")
        with Horizontal(id="actionbar"):
            for key_label, desc, action_name in _FOOTER_ACTIONS:
                lbl = Text(no_wrap=True)
                lbl.append(key_label, style="bold #9cdcfe")
                lbl.append(f" {desc}", style="#cccccc")
                yield Button(lbl, id=f"act-{action_name}", classes="action-btn")

    async def on_mount(self) -> None:
        if self._start_server:
            self._server = LocalDiffServer(
                on_event=self._handle_incoming_event,
                host=self._host,
                port=self._port,
            )
            try:
                await self._server.start()
            except OSError as exc:
                self.notify(
                    f"Nao foi possivel abrir porta {self._port}: {exc}",
                    severity="error",
                )
        if self._watch_factory is not None:
            self._watch_task = self._watch_factory(self.push_event)
        self._update_statusbar()

    async def on_unmount(self) -> None:
        if self._watch_task is not None:
            self._watch_task.cancel()
            try:
                await self._watch_task
            except asyncio.CancelledError:
                pass
        if self._server is not None:
            await self._server.stop()

    async def _handle_incoming_event(self, event: DiffEvent) -> None:
        self.push_event(event)

    def push_event(self, event: DiffEvent) -> None:
        """Registra um novo DiffEvent e faz auto-foco nele."""
        computed = compute_diff(
            event,
            context_lines=self._context_lines,
            full_file=self._full_file,
        )
        self._events.append(event)
        self._events_by_id[event.id] = event

        sidebar = self.query_one("#sidebar", DiffSidebar)
        sidebar.add_entry(event, computed.additions, computed.deletions)
        self._display_event(event, computed, jump_first_hunk=True)

    def _display_event(
        self,
        event: DiffEvent,
        computed: ComputedDiff | None = None,
        *,
        jump_first_hunk: bool = True,
    ) -> None:
        if computed is None:
            computed = compute_diff(
                event,
                context_lines=self._context_lines,
                full_file=self._full_file,
            )
        self._active_event_id = event.id
        self._active_computed = computed

        diff_view = self.query_one(DiffCodeView)
        diff_view.show_diff(
            computed,
            side_by_side=self._side_by_side,
            jump_first_hunk=jump_first_hunk,
        )
        self._update_topbar(event, computed)
        self._update_statusbar()

    def _update_topbar(self, event: DiffEvent, computed: ComputedDiff) -> None:
        file_label = self.query_one("#topbar-file", Static)
        meta_label = self.query_one("#topbar-meta", Static)

        _, folder_label, rel_path = resolve_workspace_info(event)
        title = Text(no_wrap=True)
        title.append(f"[{folder_label}] ", style="bold #9cdcfe")
        title.append(Path(rel_path).name or rel_path, style="bold #ffffff")
        if rel_path and Path(rel_path).name != rel_path:
            title.append(f"  ({rel_path})", style="#858585")
        file_label.update(title)

        meta = Text(no_wrap=True)
        if event.source == DiffSource.PROPOSED:
            meta.append(" PROPOSTO ", style="bold #1e1e1e on #cca700")
        else:
            meta.append(" APLICADO ", style="bold #1e1e1e on #4ec9b0")
        meta.append(f"  {event.agent.value}", style="#9cdcfe")
        meta.append(f"  +{computed.additions}", style="bold #73c991")
        meta.append(f" -{computed.deletions}", style="bold #f14c4c")
        meta_label.update(meta)

    def _update_statusbar(self) -> None:
        left = self.query_one("#status-left", Static)
        right = self.query_one("#status-right", Static)

        port_info = (
            f"IPC http://{self._host}:{self.bound_port}"
            if self._server is not None
            else "IPC desativado"
        )
        watch_info = " | Git Watch ON" if self._watch_task is not None else ""
        left.update(f" vdiff | {port_info}{watch_info} | {len(self._events)} diff(s)")

        mode_str = "Side-by-Side" if self._side_by_side else "Unified"
        ctx_str = "Arquivo Inteiro" if self._full_file else f"Contexto {self._context_lines}L"
        right.update(f"{mode_str} | {ctx_str} ")

    def on_diff_sidebar_diff_selected(self, message: DiffSidebar.DiffSelected) -> None:
        if message.event_id == self._active_event_id:
            return
        event = self._events_by_id.get(message.event_id)
        if event is not None:
            self._display_event(event, jump_first_hunk=True)

    def on_diff_sidebar_resize_requested(self, message: DiffSidebar.ResizeRequested) -> None:
        self._resize_sidebar(message.delta)

    def _resize_sidebar(self, delta: int) -> None:
        sidebar = self.query_one("#sidebar", DiffSidebar)
        if sidebar.has_class("hidden"):
            sidebar.remove_class("hidden")
        self._sidebar_width = max(16, min(54, self._sidebar_width + delta))
        sidebar.styles.width = self._sidebar_width
        if self._side_by_side and self._active_computed is not None:
            self.call_after_refresh(
                lambda: self.query_one(DiffCodeView).show_diff(
                    self._active_computed,  # type: ignore[arg-type]
                    side_by_side=True,
                    jump_first_hunk=False,
                )
            )

    def action_shrink_sidebar(self) -> None:
        self._resize_sidebar(-4)

    def action_expand_sidebar(self) -> None:
        self._resize_sidebar(4)

    async def on_button_pressed(self, event: Button.Pressed) -> None:
        btn_id = event.button.id or ""
        if btn_id == "btn-toggle-sidebar":
            self.action_toggle_sidebar()
        elif btn_id.startswith("act-"):
            action_name = btn_id[4:]
            await self.run_action(action_name)

    def action_toggle_sidebar(self) -> None:
        sidebar = self.query_one("#sidebar", DiffSidebar)
        sidebar.toggle_class("hidden")
        btn = self.query_one("#btn-toggle-sidebar", Button)
        btn.label = "▶" if sidebar.has_class("hidden") else "◀"
        if self._side_by_side and self._active_computed is not None:
            self.call_after_refresh(
                lambda: self.query_one(DiffCodeView).show_diff(
                    self._active_computed,  # type: ignore[arg-type]
                    side_by_side=True,
                    jump_first_hunk=False,
                )
            )

    def action_toggle_view_mode(self) -> None:
        self._side_by_side = not self._side_by_side
        self.query_one(DiffCodeView).set_mode(self._side_by_side)
        self._update_statusbar()

    def action_toggle_full_file(self) -> None:
        self._full_file = not self._full_file
        if self._active_event_id and self._active_event_id in self._events_by_id:
            self._display_event(
                self._events_by_id[self._active_event_id],
                jump_first_hunk=False,
            )
        else:
            self._update_statusbar()

    def action_more_context(self) -> None:
        if self._full_file:
            return
        self._context_lines = min(200, self._context_lines + 5)
        if self._active_event_id and self._active_event_id in self._events_by_id:
            self._display_event(
                self._events_by_id[self._active_event_id],
                jump_first_hunk=False,
            )
        else:
            self._update_statusbar()

    def action_less_context(self) -> None:
        if self._full_file:
            return
        self._context_lines = max(0, self._context_lines - 5)
        if self._active_event_id and self._active_event_id in self._events_by_id:
            self._display_event(
                self._events_by_id[self._active_event_id],
                jump_first_hunk=False,
            )
        else:
            self._update_statusbar()

    def action_next_hunk(self) -> None:
        cur, total = self.query_one(DiffCodeView).next_hunk()
        if total > 0:
            self.notify(f"Hunk {cur}/{total}", timeout=1.2)

    def action_prev_hunk(self) -> None:
        cur, total = self.query_one(DiffCodeView).prev_hunk()
        if total > 0:
            self.notify(f"Hunk {cur}/{total}", timeout=1.2)

    def action_prev_diff(self) -> None:
        if not self._events or not self._active_event_id:
            return
        ids = [e.id for e in self._events]
        idx = ids.index(self._active_event_id)
        if idx > 0:
            target = self._events[idx - 1]
            self.query_one("#sidebar", DiffSidebar).select_by_event_id(target.id)
            self._display_event(target, jump_first_hunk=True)

    def action_next_diff(self) -> None:
        if not self._events or not self._active_event_id:
            return
        ids = [e.id for e in self._events]
        idx = ids.index(self._active_event_id)
        if idx < len(self._events) - 1:
            target = self._events[idx + 1]
            self.query_one("#sidebar", DiffSidebar).select_by_event_id(target.id)
            self._display_event(target, jump_first_hunk=True)

    def action_clear_history(self) -> None:
        self._events.clear()
        self._events_by_id.clear()
        self._active_event_id = None
        self._active_computed = None
        self.query_one("#sidebar", DiffSidebar).clear_entries()
        self.query_one(DiffCodeView).clear_diff()
        self.query_one("#topbar-file", Static).update("vdiff — nenhum diff aberto")
        self.query_one("#topbar-meta", Static).update("")
        self._update_statusbar()
