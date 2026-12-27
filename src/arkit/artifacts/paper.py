"""Artifact kind `paper`: papers/<name>/ as left by the capability `write`."""
from __future__ import annotations

import json
from pathlib import Path

DESC_ZH = ("论文目录 papers/<name>/：final/paper.pdf（没有 LaTeX 时是 final/paper.tex 加 final/BUILD_SKIPPED）、"
           "final/trace.md（数字出处、降级说明、留给通讯作者的问题）、state.json（写到哪一步）")


def check(path: Path, project=None) -> list[str]:
    d, bad = Path(path), []
    try:
        s = json.loads((d / "state.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return [f"{d.name}/state.json 不存在或读不出来"]
    if not isinstance(s, dict) or s.get("from") != "done":
        bad.append(f"论文还没有写完：state.json 的 from 是 {s.get('from') if isinstance(s, dict) else None!r}，应为 done")
    fin = d / "final"
    pdf, tex = fin / "paper.pdf", fin / "paper.tex"
    if pdf.is_file():
        if pdf.stat().st_size < 200 or pdf.read_bytes()[:5] != b"%PDF-":
            bad.append("final/paper.pdf 不是有效的 PDF")
    elif not (tex.is_file() and tex.stat().st_size and (fin / "BUILD_SKIPPED").is_file()):
        bad.append("final/ 里既没有 paper.pdf，也没有 paper.tex 加 BUILD_SKIPPED（说明为什么没有排版）")
    if not ((fin / "trace.md").is_file() and (fin / "trace.md").stat().st_size):
        bad.append("缺 final/trace.md（数字出处与遗留问题）")
    return bad
