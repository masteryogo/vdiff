# vdiff

Visualizador de diff no terminal estilo **VS Code Dark+** para code agents (**Antigravity**, **Claude Code**, **Codex** e qualquer outro CLI via Git watcher).

Roda num painel dividido (split pane) ao lado do seu agente e mostra as **linhas reais do arquivo** (com numeração verdadeira, syntax highlighting, word-level diff, contexto expansível e alternância *Unified* / *Side-by-Side*), capturando tanto **edições de ferramentas** (`edit_file`, `write_file`, `Edit`, `Write`) quanto **diffs propostos em Markdown no chat**.

## Instalação

Com `uv`:

```powershell
cd C:\Users\joaop\Workspaces\minhas-coisas\vdiff
uv tool install --editable .
```

Ou rodando direto do ambiente do projeto:

```powershell
uv sync --extra dev
uv run vdiff
```

## Uso rápido

1. Abra um split pane no seu terminal (Windows Terminal: `Alt+Shift++`) e inicie o viewer:
   ```powershell
   vdiff
   ```
   *(Para Codex ou outros CLIs sem hooks, ative o fallback por Git watcher:)*
   ```powershell
   vdiff --watch C:\caminho\do\repositorio
   ```

2. Configure os hooks dos seus agentes uma única vez:
   ```powershell
   vdiff install antigravity
   vdiff install claude
   ```
   *(Use `--project <dir>` para instalar apenas num projeto específico, ou `--dry-run` para pré-visualizar o JSON.)*

## Atalhos na TUI

| Tecla | Ação |
| :--- | :--- |
| `Ctrl+B` | Mostrar / ocultar sidebar de diffs da sessão |
| `v` | Alternar entre **Unified** e **Side-by-Side** |
| `f` | Alternar entre **Contexto expansível (12L)** e **Arquivo inteiro** |
| `+` / `-` | Aumentar / diminuir linhas de contexto |
| `n` / `p` | Pular para o próximo hunk / hunk anterior |
| `[` / `]` | Navegar para o diff anterior / próximo diff |
| `c` | Limpar histórico da sessão |
| `q` | Sair |
