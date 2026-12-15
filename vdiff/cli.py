"""Interface de linha de comando (CLI) do vdiff."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from vdiff import __version__
from vdiff.adapters.git_watcher import watch_git_repo
from vdiff.adapters.hook_handler import process_hook_payload
from vdiff.adapters.installer import (
    get_antigravity_skill_path,
    get_claude_command_path,
    install_antigravity,
    install_claude,
    uninstall_antigravity,
    uninstall_claude,
)
from vdiff.models import AgentType, DiffEvent, DiffSource
from vdiff.server import DEFAULT_HOST, get_default_port, send_events


def _cmd_emit(args: argparse.Namespace) -> int:
    """Subcomando chamado pelos hooks (le JSON do stdin e envia ao vdiff)."""
    raw_input = sys.stdin.read() if not sys.stdin.isatty() else ""
    if raw_input.strip():
        try:
            payload = json.loads(raw_input)
        except json.JSONDecodeError:
            payload = None
        if isinstance(payload, dict):
            events = process_hook_payload(
                payload,
                agent=AgentType.parse(args.agent),
                event_kind=args.event,
            )
            if events:
                send_events(events, host=args.host, port=args.port)

    # Sempre responde JSON valido vazio no stdout para nao interferir nas permissoes do agente
    sys.stdout.write("{}\n")
    sys.stdout.flush()
    return 0


def _cmd_send(args: argparse.Namespace) -> int:
    """Envia manualmente um diff para uma instancia aberta do vdiff (util para testes)."""
    file_path = args.file
    old_content: str | None = None
    new_content: str | None = None
    raw_patch: str | None = None

    if args.patch:
        raw_patch = Path(args.patch).read_text(encoding="utf-8")
    else:
        if args.old:
            old_content = Path(args.old).read_text(encoding="utf-8")
        new_content = Path(file_path).read_text(encoding="utf-8")

    event = DiffEvent(
        file_path=file_path,
        agent=AgentType.parse(args.agent),
        source=DiffSource.parse(args.source),
        workspace=str(Path.cwd()),
        old_content=old_content,
        new_content=new_content,
        raw_patch=raw_patch,
    )
    ok = send_events([event], host=args.host, port=args.port, timeout=1.0)
    if not ok:
        sys.stderr.write(
            f"Nao foi possivel conectar ao vdiff em http://{args.host}:{args.port}. "
            "Abra 'vdiff' em outro painel primeiro.\n"
        )
        return 1
    return 0


def _cmd_install(args: argparse.Namespace) -> int:
    project_dir = Path(args.project) if args.project else None
    targets = ["antigravity", "claude"] if args.agent == "all" else [args.agent]

    for target in targets:
        if target == "antigravity":
            path, data = install_antigravity(
                project_dir=project_dir,
                dry_run=args.dry_run,
            )
            extra = get_antigravity_skill_path(project_dir)
        else:
            path, data = install_claude(
                project_dir=project_dir,
                dry_run=args.dry_run,
            )
            extra = get_claude_command_path(project_dir)

        if args.dry_run:
            print(f"[dry-run] ({target}) Hooks destino: {path}")
            print(f"[dry-run] ({target}) Skill/Comando destino: {extra}")
            print(json.dumps(data, indent=2, ensure_ascii=False))
        else:
            print(f"[{target}] Hooks instalados em: {path}")
            print(f"[{target}] Skill/Comando instalado em: {extra}")
    return 0


def _cmd_uninstall(args: argparse.Namespace) -> int:
    project_dir = Path(args.project) if args.project else None
    targets = ["antigravity", "claude"] if args.agent == "all" else [args.agent]

    for target in targets:
        if target == "antigravity":
            path, removed = uninstall_antigravity(project_dir=project_dir)
        else:
            path, removed = uninstall_claude(project_dir=project_dir)

        if removed:
            print(f"[{target}] Hooks e skill/comando do vdiff removidos ({path})")
        else:
            print(f"[{target}] Nenhum hook ou skill do vdiff encontrado em: {path}")
    return 0


def _cmd_tui(args: argparse.Namespace) -> int:
    from vdiff.ui.app import VDiffApp

    watch_factory = None
    if args.watch:
        watch_path = Path(args.watch).resolve()

        def _factory(push_cb):
            return asyncio.create_task(watch_git_repo(watch_path, push_cb))

        watch_factory = _factory

    app = VDiffApp(
        host=args.host,
        port=args.port,
        side_by_side=args.split,
        context_lines=args.context,
        watch_factory=watch_factory,
    )
    app.run()
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="vdiff",
        description="Terminal diff viewer estilo VS Code para code agents (Antigravity, Claude Code, Codex).",
    )
    parser.add_argument("--version", action="version", version=f"vdiff {__version__}")
    parser.add_argument("--host", default=DEFAULT_HOST, help="Host IPC local (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=get_default_port(), help="Porta IPC local (default: 47821)")
    parser.add_argument("--split", action="store_true", help="Iniciar em modo Side-by-Side")
    parser.add_argument("--context", type=int, default=12, help="Linhas de contexto ao redor das mudancas (default: 12)")
    parser.add_argument("--watch", metavar="DIR", help="Monitorar um repositorio Git (fallback para Codex/outros)")

    sub = parser.add_subparsers(dest="command")

    p_emit = sub.add_parser("emit", help="Processa payload JSON de hook via stdin e envia ao vdiff")
    p_emit.add_argument("--agent", default="unknown", help="Agente de origem (antigravity, claude, codex)")
    p_emit.add_argument("--event", default="auto", choices=["auto", "pre-tool", "post-tool", "stop"])
    p_emit.add_argument("--host", default=DEFAULT_HOST)
    p_emit.add_argument("--port", type=int, default=get_default_port())

    p_send = sub.add_parser("send", help="Envia um diff manualmente para o vdiff aberto")
    p_send.add_argument("file", help="Caminho do arquivo")
    p_send.add_argument("--old", help="Arquivo com versao anterior")
    p_send.add_argument("--patch", help="Arquivo com unified diff (.patch/.diff)")
    p_send.add_argument("--agent", default="unknown")
    p_send.add_argument("--source", default="proposed", choices=["proposed", "applied"])
    p_send.add_argument("--host", default=DEFAULT_HOST)
    p_send.add_argument("--port", type=int, default=get_default_port())

    p_inst = sub.add_parser("install", help="Configura hooks e skill/slash command para um code agent")
    p_inst.add_argument("agent", choices=["antigravity", "claude", "all"])
    p_inst.add_argument("--project", metavar="DIR", help="Instalar apenas no projeto (default: global)")
    p_inst.add_argument("--dry-run", action="store_true", help="Apenas exibir o JSON sem salvar")

    p_uninst = sub.add_parser("uninstall", help="Remove hooks e skill/slash command do vdiff")
    p_uninst.add_argument("agent", choices=["antigravity", "claude", "all"])
    p_uninst.add_argument("--project", metavar="DIR", help="Remover da config do projeto (default: global)")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "emit":
        return _cmd_emit(args)
    if args.command == "send":
        return _cmd_send(args)
    if args.command == "install":
        return _cmd_install(args)
    if args.command == "uninstall":
        return _cmd_uninstall(args)
    return _cmd_tui(args)


if __name__ == "__main__":
    raise SystemExit(main())
