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


def get_antigravity_skill_path(project_dir: Path | None = None) -> Path:
    if project_dir is not None:
        return project_dir.resolve() / ".agents" / "skills" / "vdiff" / "SKILL.md"
    return Path.home() / ".gemini" / "config" / "skills" / "vdiff" / "SKILL.md"


def get_claude_settings_path(project_dir: Path | None = None) -> Path:
    if project_dir is not None:
        return project_dir.resolve() / ".claude" / "settings.json"
    return Path.home() / ".claude" / "settings.json"


def get_claude_command_path(project_dir: Path | None = None) -> Path:
    if project_dir is not None:
        return project_dir.resolve() / ".claude" / "commands" / "vdiff.md"
    return Path.home() / ".claude" / "commands" / "vdiff.md"


_ANTIGRAVITY_SKILL_MD = """---
name: vdiff
description: Abre o visualizador de diff TUI `vdiff` em uma nova aba do Windows Terminal. Use sempre que o usuario pedir "inicie o vdiff", "abra o vdiff", "/vdiff" ou quiser ver diffs em aba dedicada.
---

# Iniciar `vdiff` em nova aba

Nunca execute `vdiff` diretamente no shell bloqueante da ferramenta, pois ele e uma TUI interativa.

## Passos

1. Verifique em PowerShell se o `vdiff` ja esta ativo em `http://127.0.0.1:47821/health`:
   ```powershell
   try { (Invoke-WebRequest -Uri "http://127.0.0.1:47821/health" -TimeoutSec 1 -UseBasicParsing).StatusCode } catch { 0 }
   ```
2. Se retornar `200`, informe que o `vdiff` ja esta rodando na porta `47821`.
3. Se retornar `0`, abra uma **nova aba** no Windows Terminal:
   - Modo padrao (hooks Antigravity/Claude):
     ```powershell
     wt -w 0 new-tab --title "vdiff" -- vdiff
     ```
   - Se o usuario pedir modo Git watcher / Codex:
     ```powershell
     wt -w 0 new-tab --title "vdiff" -- vdiff --watch "<caminho_do_workspace>"
     ```
4. Confirme em uma frase que a aba do `vdiff` foi aberta.
"""

_CLAUDE_COMMAND_MD = """---
description: Abre o painel TUI do vdiff em uma nova aba do Windows Terminal (ou verifica se ja esta rodando).
---

O usuario pediu para iniciar/abrir o `vdiff` ($ARGUMENTS).

Execute os passos abaixo usando a ferramenta de shell:

1. Verifique se o `vdiff` ja esta rodando na porta local `47821`:
   ```powershell
   try { $r = Invoke-WebRequest -Uri "http://127.0.0.1:47821/health" -TimeoutSec 1 -UseBasicParsing; if ($r.StatusCode -eq 200) { "ALREADY_RUNNING" } } catch { "NOT_RUNNING" }
   ```
2. Se retornar `ALREADY_RUNNING`, apenas avise o usuario que o `vdiff` ja esta ativo na porta `47821`.
3. Se retornar `NOT_RUNNING`, abra o `vdiff` em uma **nova aba** do Windows Terminal (nunca rode `vdiff` bloqueando o proprio shell):
   - Se `$ARGUMENTS` mencionar `watch` ou `git`, rode:
     `wt -w 0 new-tab --title "vdiff" -- vdiff --watch .`
   - Caso contrario, rode:
     `wt -w 0 new-tab --title "vdiff" -- vdiff`
4. Responda em uma linha confirmando que a aba do `vdiff` foi aberta.
"""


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
    skill_path = get_antigravity_skill_path(project_dir)
    if not dry_run:
        _save_json(target, data)
        skill_path.parent.mkdir(parents=True, exist_ok=True)
        skill_path.write_text(_ANTIGRAVITY_SKILL_MD, encoding="utf-8")
    return target, data


def uninstall_antigravity(*, project_dir: Path | None = None) -> tuple[Path, bool]:
    target = get_antigravity_hooks_path(project_dir)
    removed = False
    if target.is_file():
        data = _load_json(target)
        if "vdiff" in data:
            del data["vdiff"]
            _save_json(target, data)
            removed = True

    skill_path = get_antigravity_skill_path(project_dir)
    if skill_path.is_file():
        skill_path.unlink()
        try:
            skill_path.parent.rmdir()
        except OSError:
            pass
        removed = True
    return target, removed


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

    cmd_path = get_claude_command_path(project_dir)
    if not dry_run:
        _save_json(target, data)
        cmd_path.parent.mkdir(parents=True, exist_ok=True)
        cmd_path.write_text(_CLAUDE_COMMAND_MD, encoding="utf-8")
    return target, data


def uninstall_claude(*, project_dir: Path | None = None) -> tuple[Path, bool]:
    target = get_claude_settings_path(project_dir)
    changed = False
    if target.is_file():
        data = _load_json(target)
        hooks = data.get("hooks")
        if isinstance(hooks, dict):
            for key in ("PreToolUse", "Stop"):
                if isinstance(hooks.get(key), list):
                    original = hooks[key]
                    filtered = [e for e in original if not _is_vdiff_claude_entry(e)]
                    if len(filtered) != len(original):
                        hooks[key] = filtered
                        changed = True
            if changed:
                _save_json(target, data)

    cmd_path = get_claude_command_path(project_dir)
    if cmd_path.is_file():
        cmd_path.unlink()
        changed = True
    return target, changed
