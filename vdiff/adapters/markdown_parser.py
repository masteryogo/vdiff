"""Extracao de blocos ```diff / ```patch de mensagens Markdown dos code agents."""

from __future__ import annotations

import re

from vdiff.models import AgentType, DiffEvent, DiffSource

_DIFF_FENCE_RE = re.compile(
    r"(?P<before>[^\n]*\n[^\n]*\n?)?```(?:diff|patch)\s*\r?\n(?P<body>.*?)```",
    re.DOTALL | re.IGNORECASE,
)
_GIT_HEADER_RE = re.compile(r"^diff --git\s+a/(.+?)\s+b/(.+)$", re.MULTILINE)
_PLUS_HEADER_RE = re.compile(r"^\+\+\+\s+(?:b/)?([^\t\r\n]+)", re.MULTILINE)
_MINUS_HEADER_RE = re.compile(r"^---\s+(?:a/)?([^\t\r\n]+)", re.MULTILINE)
_INLINE_PATH_RE = re.compile(
    r"`([^`\r\n]+?\.[a-zA-Z0-9]{1,10})`|(?:^|[\s(*:])([a-zA-Z0-9_./\\-]+\.[a-zA-Z0-9]{1,10})(?:$|[\s)*:,])"
)


def _clean_path(raw: str) -> str:
    cleaned = raw.strip().strip("\"'`")
    if cleaned in ("/dev/null", "dev/null", ""):
        return ""
    if cleaned.startswith(("a/", "b/")):
        cleaned = cleaned[2:]
    return cleaned


def _guess_path_from_context(before_text: str) -> str:
    if not before_text:
        return ""
    # Procura de tras para frente na linha mais proxima do bloco ```diff
    for line in reversed(before_text.splitlines()):
        stripped = line.strip()
        if not stripped:
            continue
        matches = list(_INLINE_PATH_RE.finditer(stripped))
        if matches:
            last = matches[-1]
            candidate = last.group(1) or last.group(2) or ""
            if candidate and not candidate.startswith(("http://", "https://")):
                return _clean_path(candidate)
    return ""


def _split_multi_file_patch(body: str) -> list[tuple[str, str]]:
    """Se um unico bloco ```diff contiver varios arquivos (diff --git), separa-os."""
    git_matches = list(_GIT_HEADER_RE.finditer(body))
    if len(git_matches) <= 1:
        # Unico arquivo no bloco
        path = ""
        if git_matches:
            path = _clean_path(git_matches[0].group(2))
        if not path:
            m_plus = _PLUS_HEADER_RE.search(body)
            if m_plus:
                path = _clean_path(m_plus.group(1))
        if not path:
            m_minus = _MINUS_HEADER_RE.search(body)
            if m_minus:
                path = _clean_path(m_minus.group(1))
        return [(path, body.strip())]

    results: list[tuple[str, str]] = []
    for idx, match in enumerate(git_matches):
        start = match.start()
        end = git_matches[idx + 1].start() if idx + 1 < len(git_matches) else len(body)
        chunk = body[start:end].strip()
        path = _clean_path(match.group(2)) or _clean_path(match.group(1))
        results.append((path, chunk))
    return results


def extract_markdown_diffs(
    markdown_text: str,
    *,
    agent: AgentType = AgentType.UNKNOWN,
    workspace: str | None = None,
) -> list[DiffEvent]:
    """Extrai todos os blocos ```diff / ```patch de um texto Markdown."""
    if not markdown_text or "```" not in markdown_text:
        return []

    events: list[DiffEvent] = []
    untitled_counter = 1

    for match in _DIFF_FENCE_RE.finditer(markdown_text):
        before = match.group("before") or ""
        body = match.group("body") or ""
        if not body.strip():
            continue

        # Ignora blocos que nao tenham nenhuma linha de diff (+ ou -)
        has_diff_lines = any(
            line.startswith(("+", "-")) and not line.startswith(("+++", "---"))
            for line in body.splitlines()
        )
        if not has_diff_lines:
            continue

        fallback_path = _guess_path_from_context(before)
        for path, patch_chunk in _split_multi_file_patch(body):
            resolved = path or fallback_path
            if not resolved:
                resolved = f"proposta-{untitled_counter}.diff"
                untitled_counter += 1
            events.append(
                DiffEvent(
                    file_path=resolved,
                    agent=agent,
                    source=DiffSource.PROPOSED,
                    workspace=workspace,
                    raw_patch=patch_chunk,
                    summary="Diff proposto no chat (Markdown)",
                )
            )

    return events
