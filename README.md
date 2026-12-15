# vdiff

Visualizador de diff no terminal estilo **VS Code Dark+** para code agents (**Antigravity**, **Claude Code**, **Codex** e qualquer outro CLI via Git watcher).

Roda em uma aba dedicada do terminal (ou painel separado) e mostra as **linhas reais do arquivo** — com numeração verdadeira, syntax highlighting, word-level diff, barra de gutter limpa (sem `+` e `-`), contexto expansível, árvore de arquivos estilo Explorer agrupada por pasta/projeto e atalhos clicáveis no rodapé.

Captura tanto **edições de ferramentas** (`edit_file`, `write_file`, `Edit`, `Write`) quanto **diffs propostos em Markdown no chat** (`PROPOSTO` vs `APLICADO`).

## Instalação

Com `uv` (a partir do repositório):

```powershell
git clone https://github.com/masteryogo/vdiff.git
cd vdiff
uv tool install --editable .
```

Ou rodando direto do ambiente de desenvolvimento:

```powershell
uv sync --extra dev
uv run vdiff
```

## Configuração automática nos agentes

Um único comando configura **hooks + skill/slash command** (e preserva seus hooks existentes):

```powershell
vdiff install all
```

- **Antigravity (`vdiff install antigravity`):** instala hooks em `~/.gemini/config/hooks.json` e a skill em `~/.gemini/config/skills/vdiff/SKILL.md` (permite pedir `"inicie o vdiff"` / `"abra o vdiff"` no chat).
- **Claude Code (`vdiff install claude`):** instala hooks em `~/.claude/settings.json` e o comando `/vdiff` em `~/.claude/commands/vdiff.md`.
- **Escopo por projeto:** passe `--project C:\caminho\do\projeto` para instalar apenas no repositório.
- **Pré-visualizar ou remover:** use `--dry-run` ou `vdiff uninstall all`.

## Uso rápido

1. Abra o `vdiff` em uma nova aba do Windows Terminal:
   - Pelo **Claude Code:** digite `/vdiff` (ou `/vdiff watch` para modo Git).
   - Pelo **Antigravity:** peça `"inicie o vdiff"` ou `"abra o vdiff"`.
   - Ou manualmente em outra aba:
     ```powershell
     vdiff
     ```
2. Para **Codex** ou qualquer CLI sem hooks, ative o fallback por Git watcher:
   ```powershell
   vdiff --watch C:\caminho\do\repositorio
   ```

## Atalhos e controles na TUI

Todos os atalhos do rodapé também são **clicáveis com o mouse**, assim como o botão `◀` / `▶` no canto superior esquerdo para fechar/abrir a árvore de arquivos.

| Tecla | Ação |
| :--- | :--- |
| `Ctrl+B` (ou botão `◀`/`▶`) | Fechar / abrir a árvore de arquivos (Explorer) |
| `,` / `.` (ou `Ctrl+Left` / `Ctrl+Right`) | Reduzir / expandir largura da sidebar |
| `v` | Alternar entre **Unified** e **Side-by-Side** |
| `f` | Alternar entre **Contexto expansível (12L)** e **Arquivo inteiro** |
| `+` / `-` | Aumentar / diminuir linhas de contexto |
| `n` / `p` | Pular para o próximo hunk / hunk anterior |
| `[` / `]` | Navegar para o diff anterior / próximo diff |
| `c` | Limpar histórico da sessão |
| `q` | Sair |

## Testes

```powershell
uv run pytest -v
```
