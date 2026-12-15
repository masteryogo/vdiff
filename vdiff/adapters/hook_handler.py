"""Adaptador unificado de hooks para Antigravity e Claude Code."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from vdiff.adapters.markdown_parser import extract_markdown_diffs
from vdiff.models import AgentType, DiffEvent, DiffSource


def _read_file_safe(path_str: str, workspace: str | None) -> str:
    p = Path(path_str)
    if not p.is_file() and workspace:
        p = Path(workspace) / path_str
    if not p.is_file():
        return ""
    try:
        return p.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        try:
            return p.read_text(encoding="latin-1")
        except OSError:
            return ""
    except OSError:
        return ""


def _extract_workspace(payload: dict[str, Any]) -> str | None:
    if isinstance(payload.get("cwd"), str) and payload["cwd"]:
        return payload["cwd"]
    ws_paths = payload.get("workspacePaths")
    if isinstance(ws_paths, list) and ws_paths and isinstance(ws_paths[0], str):
        return ws_paths[0]
    return None


def _extract_tool_info(payload: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    # Formato Antigravity: {"toolCall": {"name": "...", "args": {...}}}
    tool_call = payload.get("toolCall")
    if isinstance(tool_call, dict):
        name = str(tool_call.get("name") or "")
        args = tool_call.get("args")
        return name, args if isinstance(args, dict) else {}

    # Formato Claude Code: {"tool_name": "...", "tool_input": {...}}
    name = str(payload.get("tool_name") or "")
    args = payload.get("tool_input")
    return name, args if isinstance(args, dict) else {}


def _apply_replacements(
    original: str,
    edits: list[tuple[str, str, bool]],
) -> str:
    """Aplica lista de (target, replacement, replace_all) sobre original."""
    updated = original
    for target, replacement, replace_all in edits:
        if not target:
            continue
        if replace_all:
            updated = updated.replace(target, replacement)
        else:
            updated = updated.replace(target, replacement, 1)
    return updated


def _handle_tool_payload(
    payload: dict[str, Any],
    agent: AgentType,
    event_kind: str,
) -> list[DiffEvent]:
    tool_name, args = _extract_tool_info(payload)
    if not tool_name:
        return []

    lower_name = tool_name.lower()
    workspace = _extract_workspace(payload)
    source = DiffSource.APPLIED

    # edit_file (Antigravity) / Edit / MultiEdit (Claude Code)
    if lower_name in ("edit_file", "edit", "multiedit", "multi_edit", "replace_file_content"):
        file_path = str(
            args.get("Path")
            or args.get("file_path")
            or args.get("TargetFile")
            or ""
        )
        if not file_path:
            return []

        disk_text = _read_file_safe(file_path, workspace)
        edits: list[tuple[str, str, bool]] = []

        if isinstance(args.get("Edits"), list):
            for item in args["Edits"]:
                if isinstance(item, dict):
                    edits.append(
                        (
                            str(item.get("Target") or ""),
                            str(item.get("Replacement") or ""),
                            True,
                        )
                    )
        elif isinstance(args.get("edits"), list):
            for item in args["edits"]:
                if isinstance(item, dict):
                    edits.append(
                        (
                            str(item.get("old_string") or ""),
                            str(item.get("new_string") or ""),
                            bool(item.get("replace_all", False)),
                        )
                    )
        elif "Target" in args and "Replacement" in args:
            edits.append(
                (str(args["Target"]), str(args["Replacement"]), True)
            )
        elif "old_string" in args and "new_string" in args:
            edits.append(
                (
                    str(args["old_string"]),
                    str(args["new_string"]),
                    bool(args.get("replace_all", False)),
                )
            )

        if not edits:
            return []

        if event_kind == "post-tool":
            # No post-tool o arquivo ja foi alterado; reconstruimos o "antes" invertendo
            reconstructed_old = _apply_replacements(
                disk_text, [(rep, tgt, ra) for tgt, rep, ra in reversed(edits)]
            )
            old_content = reconstructed_old
            new_content = disk_text
        else:
            old_content = disk_text
            new_content = _apply_replacements(disk_text, edits)

        return [
            DiffEvent(
                file_path=file_path,
                agent=agent,
                source=source,
                workspace=workspace,
                old_content=old_content,
                new_content=new_content,
                tool_name=tool_name,
            )
        ]

    # write_file (Antigravity) / Write (Claude Code)
    if lower_name in ("write_file", "write", "write_to_file"):
        file_path = str(
            args.get("Path")
            or args.get("file_path")
            or args.get("TargetFile")
            or ""
        )
        if not file_path:
            return []

        content = args.get("Content")
        if content is None:
            content = args.get("content")
        if content is None:
            return []

        content_str = str(content)
        disk_text = _read_file_safe(file_path, workspace)
        is_append = bool(args.get("Append", False))

        if event_kind == "post-tool":
            old_content = ""
            new_content = disk_text or content_str
        else:
            old_content = disk_text
            new_content = (disk_text + content_str) if is_append else content_str

        return [
            DiffEvent(
                file_path=file_path,
                agent=agent,
                source=source,
                workspace=workspace,
                old_content=old_content,
                new_content=new_content,
                tool_name=tool_name,
            )
        ]

    return []


def _extract_last_assistant_text_from_jsonl(transcript_path: str) -> str:
    """Le um transcript JSONL (Antigravity ou Claude Code) e retorna a ultima fala do assistente."""
    path = Path(transcript_path)
    if not path.is_file():
        return ""
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ""

    for raw_line in reversed(lines):
        raw_line = raw_line.strip()
        if not raw_line:
            continue
        try:
            entry = json.loads(raw_line)
        except json.JSONDecodeError:
            continue
        if not isinstance(entry, dict):
            continue

        text = _extract_assistant_text_from_entry(entry)
        if text and "```" in text:
            return text
        if text:
            # Achou a ultima resposta do assistente (mesmo sem bloco diff) -> para
            return text
    return ""


def _extract_assistant_text_from_entry(entry: dict[str, Any]) -> str:
    """Extrai texto de assistente em multiplos formatos de transcript JSONL."""
    # Formato Claude Code: {"type": "assistant", "message": {"role": "assistant", "content": [...]}}
    msg = entry.get("message")
    if isinstance(msg, dict) and msg.get("role") == "assistant":
        content = msg.get("content")
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            parts = [
                str(block.get("text", ""))
                for block in content
                if isinstance(block, dict) and block.get("type") == "text"
            ]
            return "\n".join(p for p in parts if p)

    # Formato direto: {"role": "assistant"|"model", "content": "..."}
    role = str(entry.get("role") or entry.get("type") or "").lower()
    if role in ("assistant", "model", "planner_response", "response"):
        for key in ("text", "response", "content", "message"):
            val = entry.get(key)
            if isinstance(val, str) and val.strip():
                return val
            if isinstance(val, list):
                parts = [
                    str(b.get("text", ""))
                    for b in val
                    if isinstance(b, dict) and isinstance(b.get("text"), str)
                ]
                joined = "\n".join(p for p in parts if p)
                if joined.strip():
                    return joined

    # Formato Antigravity transcript.jsonl (campos aninhados de resposta)
    for key in ("plannerResponse", "assistantMessage", "output"):
        nested = entry.get(key)
        if isinstance(nested, dict):
            for subkey in ("response", "modifiedResponse", "text", "content"):
                val = nested.get(subkey)
                if isinstance(val, str) and val.strip():
                    return val

    return ""


def process_hook_payload(
    payload: dict[str, Any],
    *,
    agent: AgentType = AgentType.UNKNOWN,
    event_kind: str = "auto",
) -> list[DiffEvent]:
    """Processa o JSON recebido via stdin de um hook e retorna DiffEvents."""
    hook_name = str(
        payload.get("hookEventName") or payload.get("hook_event_name") or ""
    ).lower()

    resolved_kind = event_kind.lower()
    if resolved_kind == "auto":
        if "pretool" in hook_name:
            resolved_kind = "pre-tool"
        elif "posttool" in hook_name:
            resolved_kind = "post-tool"
        elif "stop" in hook_name or "postinvocation" in hook_name:
            resolved_kind = "stop"
        elif "toolCall" in payload or "tool_name" in payload:
            resolved_kind = "pre-tool"
        else:
            resolved_kind = "stop"

    if resolved_kind in ("pre-tool", "post-tool"):
        return _handle_tool_payload(payload, agent, resolved_kind)

    if resolved_kind == "stop":
        workspace = _extract_workspace(payload)
        # Permite passar texto direto (ex.: testes ou hooks customizados)
        direct_text = payload.get("assistant_message") or payload.get("response")
        if isinstance(direct_text, str) and direct_text.strip():
            return extract_markdown_diffs(
                direct_text, agent=agent, workspace=workspace
            )

        transcript = payload.get("transcriptPath") or payload.get("transcript_path")
        if isinstance(transcript, str) and transcript:
            last_text = _extract_last_assistant_text_from_jsonl(transcript)
            if last_text:
                return extract_markdown_diffs(
                    last_text, agent=agent, workspace=workspace
                )

    return []
