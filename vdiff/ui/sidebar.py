"""Sidebar estilo Explorer (arvore de arquivos do VS Code) agrupada por pasta."""

from __future__ import annotations

from pathlib import Path

from rich.text import Text
from textual.app import ComposeResult
from textual.containers import Vertical
from textual.message import Message
from textual.widgets import Label, Tree
from textual.widgets.tree import TreeNode

from vdiff.models import DiffEvent, DiffSource


def resolve_workspace_info(event: DiffEvent) -> tuple[str, str, str]:
    """Retorna (group_key, folder_label, display_rel_path) para agrupar por pasta."""
    raw_file = event.file_path or ""
    file_p = Path(raw_file)

    if event.workspace:
        ws_p = Path(event.workspace)
        group_key = str(ws_p).rstrip("\\/").lower() or "__root__"
        folder_label = ws_p.name or str(ws_p)
        rel_path = raw_file
        if file_p.is_absolute():
            try:
                rel_path = str(file_p.relative_to(ws_p))
            except ValueError:
                rel_path = raw_file
        return group_key, folder_label, rel_path

    if file_p.is_absolute():
        parent = file_p.parent
        group_key = str(parent).rstrip("\\/").lower() or "__root__"
        folder_label = parent.name or str(parent)
        return group_key, folder_label, file_p.name

    return "__default__", "Sem pasta", raw_file


def _build_leaf_label(event: DiffEvent, filename: str, additions: int, deletions: int) -> Text:
    t = Text(no_wrap=True)
    if event.source == DiffSource.PROPOSED:
        t.append("P ", style="bold #cca700")
    else:
        t.append("A ", style="bold #4ec9b0")
    t.append(filename, style="#e0e0e0")
    t.append(f" +{additions}", style="#73c991")
    t.append(f" -{deletions}", style="#f14c4c")
    t.append(f" ({event.agent.value})", style="#6b6b6b")
    return t


def _build_workspace_label(folder_label: str, count: int) -> Text:
    t = Text(no_wrap=True)
    t.append(folder_label, style="bold #9cdcfe")
    t.append(f" ({count})", style="#858585")
    return t


class DiffSidebar(Vertical):
    """Barra lateral estilo VS Code Explorer com arvore de pastas e arquivos."""

    class DiffSelected(Message):
        def __init__(self, event_id: str) -> None:
            super().__init__()
            self.event_id = event_id

    class ResizeRequested(Message):
        def __init__(self, delta: int) -> None:
            super().__init__()
            self.delta = delta

    def __init__(self, **kwargs: object) -> None:
        super().__init__(**kwargs)
        self._workspace_nodes: dict[str, TreeNode[str]] = {}
        self._workspace_labels: dict[str, str] = {}
        self._workspace_counts: dict[str, int] = {}
        self._dir_nodes: dict[tuple[str, tuple[str, ...]], TreeNode[str]] = {}
        self._nodes_by_event_id: dict[str, TreeNode[str]] = {}
        self._total_count: int = 0
        self._active_event_id: str | None = None

    def compose(self) -> ComposeResult:
        yield Label("EXPLORER (0)", id="sidebar-header")
        tree: Tree[str] = Tree("root", id="diff-tree")
        tree.show_root = False
        tree.guide_depth = 2
        yield tree

    def on_mount(self) -> None:
        self.query_one("#diff-tree", Tree).root.expand()

    def add_entry(self, event: DiffEvent, additions: int, deletions: int) -> None:
        tree = self.query_one("#diff-tree", Tree)
        group_key, folder_label, rel_path = resolve_workspace_info(event)

        ws_node = self._workspace_nodes.get(group_key)
        if ws_node is None:
            self._workspace_labels[group_key] = folder_label
            self._workspace_counts[group_key] = 0
            ws_node = tree.root.add(
                _build_workspace_label(folder_label, 0),
                expand=True,
            )
            self._workspace_nodes[group_key] = ws_node

        self._workspace_counts[group_key] += 1
        ws_node.set_label(
            _build_workspace_label(folder_label, self._workspace_counts[group_key])
        )
        ws_node.expand()

        # Cria nos de subpastas intermediarias
        rel_p = Path(rel_path)
        parts = [p for p in rel_p.parts[:-1] if p not in (".", "", "/", "\\")]
        parent_node = ws_node
        acc: list[str] = []
        for part in parts:
            acc.append(part.lower())
            dir_key = (group_key, tuple(acc))
            dir_node = self._dir_nodes.get(dir_key)
            if dir_node is None:
                dir_node = parent_node.add(
                    Text(part, style="#cccccc", no_wrap=True),
                    expand=True,
                )
                self._dir_nodes[dir_key] = dir_node
            else:
                dir_node.expand()
            parent_node = dir_node

        filename = rel_p.name or rel_path
        leaf = parent_node.add_leaf(
            _build_leaf_label(event, filename, additions, deletions),
            data=event.id,
        )
        self._nodes_by_event_id[event.id] = leaf
        self._total_count += 1
        self._active_event_id = event.id

        self._update_header()
        tree.select_node(leaf)
        tree.scroll_to_node(leaf)

    def select_by_event_id(self, event_id: str) -> None:
        node = self._nodes_by_event_id.get(event_id)
        if node is None:
            return
        self._active_event_id = event_id
        cur = node.parent
        while cur is not None:
            cur.expand()
            cur = cur.parent
        tree = self.query_one("#diff-tree", Tree)
        tree.select_node(node)
        tree.scroll_to_node(node)

    def clear_entries(self) -> None:
        self._workspace_nodes.clear()
        self._workspace_labels.clear()
        self._workspace_counts.clear()
        self._dir_nodes.clear()
        self._nodes_by_event_id.clear()
        self._total_count = 0
        self._active_event_id = None
        tree = self.query_one("#diff-tree", Tree)
        tree.clear()
        tree.root.expand()
        self._update_header()

    def _update_header(self) -> None:
        folder_count = len(self._workspace_nodes)
        label = (
            f"EXPLORER ({self._total_count}) • {folder_count} pasta(s)"
            if folder_count > 1
            else f"EXPLORER ({self._total_count})"
        )
        self.query_one("#sidebar-header", Label).update(label)

    def on_tree_node_selected(self, event: Tree.NodeSelected[str]) -> None:
        if isinstance(event.node.data, str) and event.node.data:
            self._active_event_id = event.node.data
            self.post_message(self.DiffSelected(event.node.data))

    def on_tree_node_highlighted(self, event: Tree.NodeHighlighted[str]) -> None:
        if isinstance(event.node.data, str) and event.node.data:
            if event.node.data != self._active_event_id:
                self._active_event_id = event.node.data
                self.post_message(self.DiffSelected(event.node.data))
