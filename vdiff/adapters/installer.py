"""Instalador e desinstalador seguro de hooks para Antigravity e Claude Code."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path
from typing import Any


def resolve_vdiff_command() -> str:
    """Resolve o comando mais confiavel para invocar o vdiff dentro de hooks.

    Usa barras normais (/) e aspas para funcionar tanto em cmd.exe quanto em Git Bash (/usr/bin/bash).
    """
    found = shutil.which("vdiff")
    if found:
        normalized = found.replace("\\", "/")
        return f'"{normalized}"'
    py = sys.executable.replace("\\", "/")
    return f'"{py}" -m vdiff'


def _load_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _save_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def get_antigravity_hooks_path(project_dir: Path | None = None) -> Path:
    if project_dir is not None:
        return project_dir.resolve() / ".agents" / "hooks.json"
    return Path.home() / ".gemini" / "config" / "hooks.json"


def get_claude_settings_path(project_dir: Path | None = None) -> Path:
    if project_dir is not None:
        return project_dir.resolve() / ".claude" / "settings.json"
    return Path.home() / ".claude" / "settings.json"


def build_antigravity_hook_entry(command: str | None = None) -> dict[str, Any]:
    cmd = command or resolve_vdiff_command()
    return {
        "enabled": True,
        "PreToolUse": [
            {
                "matcher": "edit_file|write_file",
                "hooks": [
                    {
                        "type": "command",
                        "command": f"{cmd} emit --agent antigravity --event pre-tool",
                        "timeout": 5,
                    }
                ],
            }
        ],
        "Stop": [
            {
                "type": "command",
                "command": f"{cmd} emit --agent antigravity --event stop",
                "timeout": 5,
            }
        ],
    }


def install_antigravity(
    *,
    project_dir: Path | None = None,
    command: str | None = None,
    dry_run: bool = False,
) -> tuple[Path, dict[str, Any]]:
    target = get_antigravity_hooks_path(project_dir)
    data = _load_json(target)
    data["vdiff"] = build_antigravity_hook_entry(command)
    if not dry_run:
        _save_json(target, data)
    return target, data


def uninstall_antigravity(*, project_dir: Path | None = None) -> tuple[Path, bool]:
    target = get_antigravity_hooks_path(project_dir)
    if not target.is_file():
        return target, False
    data = _load_json(target)
    if "vdiff" not in data:
        return target, False
    del data["vdiff"]
    _save_json(target, data)
    return target, True


def _is_vdiff_claude_entry(entry: Any) -> bool:
    if not isinstance(entry, dict):
        return False
    hooks = entry.get("hooks")
    if not isinstance(hooks, list):
        return False
    return any(
        isinstance(h, dict) and "emit --agent claude" in str(h.get("command", ""))
        for h in hooks
    )


def install_claude(
    *,
    project_dir: Path | None = None,
    command: str | None = None,
    dry_run: bool = False,
) -> tuple[Path, dict[str, Any]]:
    cmd = command or resolve_vdiff_command()
    target = get_claude_settings_path(project_dir)
    data = _load_json(target)
    hooks = data.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        hooks = {}
        data["hooks"] = hooks

    pre_list = [e for e in hooks.get("PreToolUse", []) if not _is_vdiff_claude_entry(e)]
    pre_list.append(
        {
            "matcher": "Edit|MultiEdit|Write",
            "hooks": [
                {
                    "type": "command",
                    "command": f"{cmd} emit --agent claude --event pre-tool",
                }
            ],
        }
    )
    hooks["PreToolUse"] = pre_list

    stop_list = [e for e in hooks.get("Stop", []) if not _is_vdiff_claude_entry(e)]
    stop_list.append(
        {
            "hooks": [
                {
                    "type": "command",
                    "command": f"{cmd} emit --agent claude --event stop",
                }
            ]
        }
    )
    hooks["Stop"] = stop_list

    if not dry_run:
        _save_json(target, data)
    return target, data


def uninstall_claude(*, project_dir: Path | None = None) -> tuple[Path, bool]:
    target = get_claude_settings_path(project_dir)
    if not target.is_file():
        return target, False
    data = _load_json(target)
    hooks = data.get("hooks")
    if not isinstance(hooks, dict):
        return target, False

    changed = False
    for key in ("PreToolUse", "Stop"):
        if isinstance(hooks.get(key), list):
            original = hooks[key]
            filtered = [e for e in original if not _is_vdiff_claude_entry(e)]
            if len(filtered) != len(original):
                hooks[key] = filtered
                changed = True

    if changed:
        _save_json(target, data)
    return target, changed
