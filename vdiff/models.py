"""Modelos de dados para eventos de diff enviados pelos code agents."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any
from uuid import uuid4


class AgentType(str, Enum):
    ANTIGRAVITY = "antigravity"
    CLAUDE = "claude"
    CODEX = "codex"
    GIT = "git"
    UNKNOWN = "unknown"

    @classmethod
    def parse(cls, value: str | None) -> AgentType:
        if not value:
            return cls.UNKNOWN
        try:
            return cls(value.lower().strip())
        except ValueError:
            return cls.UNKNOWN


class DiffSource(str, Enum):
    PROPOSED = "proposed"  # Markdown no chat ou PreToolUse antes de gravar
    APPLIED = "applied"    # PostToolUse ou Git watcher (ja gravado no disco)

    @classmethod
    def parse(cls, value: str | None) -> DiffSource:
        if not value:
            return cls.APPLIED
        try:
            return cls(value.lower().strip())
        except ValueError:
            return cls.APPLIED


@dataclass(slots=True)
class DiffEvent:
    """Representa um diff capturado de um code agent ou do Git watcher."""

    file_path: str
    agent: AgentType = AgentType.UNKNOWN
    source: DiffSource = DiffSource.APPLIED
    workspace: str | None = None
    old_content: str | None = None
    new_content: str | None = None
    raw_patch: str | None = None
    tool_name: str | None = None
    summary: str | None = None
    id: str = field(default_factory=lambda: uuid4().hex[:10])
    timestamp: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="seconds")
    )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "timestamp": self.timestamp,
            "agent": self.agent.value,
            "source": self.source.value,
            "file_path": self.file_path,
            "workspace": self.workspace,
            "old_content": self.old_content,
            "new_content": self.new_content,
            "raw_patch": self.raw_patch,
            "tool_name": self.tool_name,
            "summary": self.summary,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> DiffEvent:
        return cls(
            id=str(data.get("id") or uuid4().hex[:10]),
            timestamp=str(
                data.get("timestamp")
                or datetime.now(timezone.utc).isoformat(timespec="seconds")
            ),
            agent=AgentType.parse(data.get("agent")),
            source=DiffSource.parse(data.get("source")),
            file_path=str(data.get("file_path") or ""),
            workspace=data.get("workspace"),
            old_content=data.get("old_content"),
            new_content=data.get("new_content"),
            raw_patch=data.get("raw_patch"),
            tool_name=data.get("tool_name"),
            summary=data.get("summary"),
        )
