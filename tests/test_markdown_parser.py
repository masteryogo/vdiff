"""Testes do parser de blocos ```diff em Markdown."""

from __future__ import annotations

from vdiff.adapters.markdown_parser import extract_markdown_diffs
from vdiff.models import AgentType, DiffSource


def test_extract_single_diff_with_context_heading() -> None:
    md = """
Proponho alterar `src/service.py`:

```diff
@@ -10,3 +10,3 @@
 def run():
-    return 1
+    return 2
```
"""
    events = extract_markdown_diffs(md, agent=AgentType.ANTIGRAVITY)
    assert len(events) == 1
    assert events[0].file_path == "src/service.py"
    assert events[0].source == DiffSource.PROPOSED
    assert events[0].agent == AgentType.ANTIGRAVITY
    assert "-    return 1" in (events[0].raw_patch or "")


def test_extract_multi_file_git_diff_block() -> None:
    md = """
```diff
diff --git a/app/a.py b/app/a.py
--- a/app/a.py
+++ b/app/a.py
@@ -1,2 +1,2 @@
-x = 1
+x = 2
diff --git a/app/b.py b/app/b.py
--- a/app/b.py
+++ b/app/b.py
@@ -1,2 +1,2 @@
-y = 3
+y = 4
```
"""
    events = extract_markdown_diffs(md, agent=AgentType.CLAUDE)
    assert len(events) == 2
    assert events[0].file_path == "app/a.py"
    assert events[1].file_path == "app/b.py"


def test_ignore_non_diff_code_blocks() -> None:
    md = """
```python
x = 1 + 2
```
"""
    assert extract_markdown_diffs(md) == []
