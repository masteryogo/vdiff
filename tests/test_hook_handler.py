"""Testes dos adaptadores de hooks (Antigravity, Claude Code) e instalador."""

from __future__ import annotations

import json
from pathlib import Path

from vdiff.adapters.hook_handler import process_hook_payload
from vdiff.adapters.installer import (
    install_antigravity,
    install_claude,
    uninstall_antigravity,
    uninstall_claude,
)
from vdiff.models import AgentType, DiffSource


def test_antigravity_pre_tool_edit_file(tmp_path: Path) -> None:
    target = tmp_path / "main.py"
    target.write_text("def greet():\n    return 'hi'\n", encoding="utf-8")

    payload = {
        "hookEventName": "PreToolUse",
        "cwd": str(tmp_path),
        "toolCall": {
            "id": "t1",
            "name": "edit_file",
            "args": {
                "Path": str(target),
                "Target": "return 'hi'",
                "Replacement": "return 'hello'",
            },
        },
    }
    events = process_hook_payload(payload, agent=AgentType.ANTIGRAVITY)
    assert len(events) == 1
    assert events[0].file_path == str(target)
    assert events[0].old_content == "def greet():\n    return 'hi'\n"
    assert events[0].new_content == "def greet():\n    return 'hello'\n"


def test_claude_pre_tool_edit(tmp_path: Path) -> None:
    target = tmp_path / "app.ts"
    target.write_text("const a = 1;\nconst b = 2;\n", encoding="utf-8")

    payload = {
        "hook_event_name": "PreToolUse",
        "cwd": str(tmp_path),
        "tool_name": "Edit",
        "tool_input": {
            "file_path": str(target),
            "old_string": "const b = 2;",
            "new_string": "const b = 42;",
        },
    }
    events = process_hook_payload(payload, agent=AgentType.CLAUDE)
    assert len(events) == 1
    assert "const b = 42;" in (events[0].new_content or "")
    assert "const b = 2;" in (events[0].old_content or "")


def test_stop_hook_reads_claude_transcript_jsonl(tmp_path: Path) -> None:
    transcript = tmp_path / "transcript.jsonl"
    entry = {
        "type": "assistant",
        "message": {
            "role": "assistant",
            "content": [
                {
                    "type": "text",
                    "text": "Veja o diff para `src/util.py`:\n```diff\n@@ -1,1 +1,1 @@\n-a = 1\n+a = 2\n```",
                }
            ],
        },
    }
    transcript.write_text(json.dumps(entry) + "\n", encoding="utf-8")

    payload = {
        "hook_event_name": "Stop",
        "cwd": str(tmp_path),
        "transcript_path": str(transcript),
    }
    events = process_hook_payload(payload, agent=AgentType.CLAUDE, event_kind="stop")
    assert len(events) == 1
    assert events[0].source == DiffSource.PROPOSED
    assert events[0].file_path == "src/util.py"


def test_installer_preserves_existing_hooks_and_uninstalls_cleanly(tmp_path: Path) -> None:
    agy_hooks = tmp_path / ".agents" / "hooks.json"
    agy_hooks.parent.mkdir(parents=True)
    agy_hooks.write_text(json.dumps({"other-hook": {"enabled": True}}), encoding="utf-8")

    path, _ = install_antigravity(project_dir=tmp_path, command="vdiff")
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert "other-hook" in saved
    assert "vdiff" in saved
    agy_skill = tmp_path / ".agents" / "skills" / "vdiff" / "SKILL.md"
    assert agy_skill.is_file()
    assert "new-tab" in agy_skill.read_text(encoding="utf-8")

    _, removed = uninstall_antigravity(project_dir=tmp_path)
    assert removed is True
    after = json.loads(path.read_text(encoding="utf-8"))
    assert "other-hook" in after
    assert "vdiff" not in after
    assert not agy_skill.exists()

    # Claude
    c_path, _ = install_claude(project_dir=tmp_path, command="vdiff")
    c_saved = json.loads(c_path.read_text(encoding="utf-8"))
    assert len(c_saved["hooks"]["PreToolUse"]) == 1
    assert len(c_saved["hooks"]["Stop"]) == 1
    claude_cmd = tmp_path / ".claude" / "commands" / "vdiff.md"
    assert claude_cmd.is_file()
    assert "new-tab" in claude_cmd.read_text(encoding="utf-8")

    # Idempotencia ao instalar 2x
    install_claude(project_dir=tmp_path, command="vdiff")
    c_saved2 = json.loads(c_path.read_text(encoding="utf-8"))
    assert len(c_saved2["hooks"]["PreToolUse"]) == 1

    _, c_removed = uninstall_claude(project_dir=tmp_path)
    assert c_removed is True
    c_after = json.loads(c_path.read_text(encoding="utf-8"))
    assert c_after["hooks"]["PreToolUse"] == []
    assert not claude_cmd.exists()
