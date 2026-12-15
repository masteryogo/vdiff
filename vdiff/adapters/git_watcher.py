"""Fallback agnostico via Git watcher para Codex e qualquer outro CLI."""

from __future__ import annotations

import asyncio
import hashlib
from collections.abc import Callable
from pathlib import Path

from vdiff.models import AgentType, DiffEvent, DiffSource

MAX_FILE_BYTES = 2 * 1024 * 1024  # 2 MB


async def _run_git(cwd: Path, *args: str) -> tuple[int, bytes]:
    proc = await asyncio.create_subprocess_exec(
        "git",
        *args,
        cwd=str(cwd),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    stdout, _ = await proc.communicate()
    return proc.returncode or 0, stdout


def _read_text_file(path: Path) -> str | None:
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    if len(raw) > MAX_FILE_BYTES or b"\x00" in raw[:4096]:
        return None
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("latin-1", errors="replace")


async def _read_git_head(repo_dir: Path, rel_path: str) -> str:
    git_path = rel_path.replace("\\", "/")
    rc, data = await _run_git(repo_dir, "show", f"HEAD:{git_path}")
    if rc != 0:
        return ""
    if b"\x00" in data[:4096]:
        return ""
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("latin-1", errors="replace")


async def watch_git_repo(
    repo_dir: Path,
    on_event: Callable[[DiffEvent], None],
    *,
    interval: float = 1.0,
) -> None:
    """Monitora mudancas em um repositorio Git e emite DiffEvents quando arquivos mudam."""
    repo_root = repo_dir.resolve()
    seen_hashes: dict[str, str] = {}

    while True:
        try:
            rc, out = await _run_git(repo_root, "status", "--porcelain", "-uall")
            if rc == 0:
                lines = out.decode("utf-8", errors="replace").splitlines()
                for line in lines:
                    if len(line) < 4:
                        continue
                    status = line[:2]
                    rel_path = line[3:].strip().strip('"')
                    if " -> " in rel_path:
                        rel_path = rel_path.split(" -> ", 1)[1].strip()
                    if not rel_path:
                        continue

                    full_path = repo_root / rel_path
                    if status.strip() == "D" or not full_path.is_file():
                        digest = "DELETED"
                        if seen_hashes.get(rel_path) == digest:
                            continue
                        seen_hashes[rel_path] = digest
                        old_text = await _read_git_head(repo_root, rel_path)
                        if old_text:
                            on_event(
                                DiffEvent(
                                    file_path=rel_path,
                                    agent=AgentType.GIT,
                                    source=DiffSource.APPLIED,
                                    workspace=str(repo_root),
                                    old_content=old_text,
                                    new_content="",
                                    summary="Arquivo removido (Git)",
                                )
                            )
                        continue

                    new_text = _read_text_file(full_path)
                    if new_text is None:
                        continue
                    digest = hashlib.sha256(new_text.encode("utf-8")).hexdigest()
                    if seen_hashes.get(rel_path) == digest:
                        continue
                    seen_hashes[rel_path] = digest

                    old_text = (
                        "" if status == "??" else await _read_git_head(repo_root, rel_path)
                    )
                    if old_text == new_text:
                        continue

                    on_event(
                        DiffEvent(
                            file_path=rel_path,
                            agent=AgentType.GIT,
                            source=DiffSource.APPLIED,
                            workspace=str(repo_root),
                            old_content=old_text,
                            new_content=new_text,
                            summary="Alteracao detectada via Git",
                        )
                    )
        except asyncio.CancelledError:
            raise
        except Exception:
            pass

        await asyncio.sleep(interval)
