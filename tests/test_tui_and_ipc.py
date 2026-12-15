"""Testes end-to-end da TUI Textual + servidor IPC local."""

from __future__ import annotations

import asyncio

from vdiff.models import AgentType, DiffEvent, DiffSource
from vdiff.server import send_events
from vdiff.ui.app import VDiffApp
from vdiff.ui.sidebar import DiffSidebar


async def test_tui_receives_ipc_event_and_toggles_views() -> None:
    app = VDiffApp(port=0, start_server=True)
    async with app.run_test(size=(120, 36)) as pilot:
        port = app.bound_port
        assert port > 0

        event = DiffEvent(
            file_path="src/example.py",
            agent=AgentType.ANTIGRAVITY,
            source=DiffSource.PROPOSED,
            old_content="def hello():\n    return 'old'\n",
            new_content="def hello():\n    return 'new'\n",
        )
        ok = await asyncio.to_thread(send_events, [event], "127.0.0.1", port, 1.0)
        assert ok is True
        await pilot.pause()

        assert len(app._events) == 1
        assert app._active_event_id == event.id

        # Alterna para Side-by-Side (v) e Arquivo Inteiro (f)
        await pilot.press("v")
        assert app._side_by_side is True

        await pilot.press("f")
        assert app._full_file is True

        # Colapsa e reabre sidebar (ctrl+b)
        sidebar = app.query_one("#sidebar", DiffSidebar)
        await pilot.press("ctrl+b")
        assert sidebar.has_class("hidden")
        await pilot.press("ctrl+b")
        assert not sidebar.has_class("hidden")

        # Limpa historico (c)
        await pilot.press("c")
        assert len(app._events) == 0


async def test_tui_multi_diff_navigation_and_context_adjust() -> None:
    app = VDiffApp(port=0, start_server=False)
    async with app.run_test(size=(120, 36)) as pilot:
        e1 = DiffEvent(
            file_path="a.py",
            agent=AgentType.CLAUDE,
            source=DiffSource.APPLIED,
            old_content="a = 1\n",
            new_content="a = 2\n",
        )
        e2 = DiffEvent(
            file_path="b.py",
            agent=AgentType.ANTIGRAVITY,
            source=DiffSource.PROPOSED,
            old_content="b = 1\n",
            new_content="b = 2\n",
        )
        app.push_event(e1)
        app.push_event(e2)
        await pilot.pause()

        assert app._active_event_id == e2.id
        await pilot.press("[")
        assert app._active_event_id == e1.id
        await pilot.press("]")
        assert app._active_event_id == e2.id

        initial_ctx = app._context_lines
        await pilot.press("=")
        assert app._context_lines == initial_ctx + 5
        await pilot.press("-")
        assert app._context_lines == initial_ctx

        # Redutor / expansor de sidebar (, / .) e botao de fechar/abrir (#btn-toggle-sidebar)
        initial_w = app._sidebar_width
        await pilot.press(",")
        assert app._sidebar_width == initial_w - 4
        await pilot.press(".")
        assert app._sidebar_width == initial_w

        from textual.widgets import Button, Static

        sidebar = app.query_one("#sidebar", DiffSidebar)
        toggle_btn = app.query_one("#btn-toggle-sidebar", Button)
        assert str(toggle_btn.label) == "◀"
        await pilot.click("#btn-toggle-sidebar")
        await pilot.pause(0.3)
        assert sidebar.has_class("hidden")
        assert str(toggle_btn.label) == "▶"
        await pilot.click("#btn-toggle-sidebar")
        await pilot.pause(0.3)
        assert not sidebar.has_class("hidden")
        assert str(toggle_btn.label) == "◀"

        # Verifica que nao ha '+' nem '-' no gutter das linhas renderizadas
        rendered_plain = app.query_one("#diff-content", Static).content.plain
        assert "1   ▎" in rendered_plain or "  1 ▎" in rendered_plain
        assert "1 + " not in rendered_plain
        assert "1 - " not in rendered_plain


async def test_tui_groups_diffs_by_workspace_folder() -> None:
    from textual.widgets import Static, Tree

    app = VDiffApp(port=0, start_server=False)
    async with app.run_test(size=(120, 36)) as pilot:
        app.push_event(
            DiffEvent(
                file_path="C:\\proj\\alpha\\src\\ui\\main.py",
                workspace="C:\\proj\\alpha",
                agent=AgentType.CLAUDE,
                source=DiffSource.APPLIED,
                old_content="x = 1\n",
                new_content="x = 2\n",
            )
        )
        app.push_event(
            DiffEvent(
                file_path="C:\\proj\\beta\\app.py",
                workspace="C:\\proj\\beta",
                agent=AgentType.ANTIGRAVITY,
                source=DiffSource.PROPOSED,
                old_content="y = 1\n",
                new_content="y = 2\n",
            )
        )
        await pilot.pause()

        tree = app.query_one("#diff-tree", Tree)
        ws_nodes = list(tree.root.children)
        assert len(ws_nodes) == 2
        assert "alpha" in ws_nodes[0].label.plain
        assert "beta" in ws_nodes[1].label.plain

        # Verifica arvore aninhada: alpha -> src -> ui -> main.py
        src_node = ws_nodes[0].children[0]
        assert src_node.label.plain == "src"
        ui_node = src_node.children[0]
        assert ui_node.label.plain == "ui"
        main_leaf = ui_node.children[0]
        assert "main.py" in main_leaf.label.plain

        topbar_text = app.query_one("#topbar-file", Static).content.plain
        assert "[beta]" in topbar_text
        assert "app.py" in topbar_text

        # Atalhos clicaveis na barra inferior
        await pilot.click("#act-toggle_view_mode")
        await pilot.pause(0.25)
        assert app._side_by_side is True
        await pilot.click("#act-toggle_full_file")
        await pilot.pause(0.25)
        assert app._full_file is True

