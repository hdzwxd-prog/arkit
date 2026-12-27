"""Artifact kind `domain`: a domain pack as the user fills it in (domain.md + journals.json)."""
from __future__ import annotations

import json
import re
from pathlib import Path

DESC_ZH = "领域包：domain.md（领域说明，问卷已答完）+ journals.json（真实的目标期刊，每刊有 id、name、family）"
_ID = re.compile(r"^[A-Za-z0-9]+$")
# what `arkit init` puts there for the user to replace; a pack that still has it has not been filled in
PLACEHOLDER_ID, _PLACEHOLDER_NAME = "EXAMPLE", re.compile(r"请替换|Example Journal of Computational Science", re.I)
_ANSWER = re.compile(r"^\s*答\s*[:：](.*)$")


def journals(path: Path) -> tuple[list[dict], list[str]]:
    """(rows, problems) of journals.json; accepts a list or {"journals": [...]}."""
    f = Path(path) / "journals.json"
    if not f.is_file():
        return [], [f"缺少 {f.name}（目标期刊列表）"]
    try:
        data = json.loads(f.read_bytes().decode("utf-8-sig"))
    except ValueError as e:
        return [], [f"journals.json 不是合法的 JSON: {e}"]
    rows = data.get("journals") if isinstance(data, dict) else data
    if not isinstance(rows, list) or not rows:
        return [], ["journals.json 应是一个非空列表，每项形如 {\"id\": \"JGCD\", \"name\": \"...\", \"family\": \"aiaa\"}"]
    bad, seen, out = [], set(), []
    for i, r in enumerate(rows):
        if not isinstance(r, dict) or not r.get("id"):
            bad.append(f"journals.json 第 {i + 1} 项缺少 id")
            continue
        j = str(r["id"])
        if not _ID.match(j):
            # the id is a directory name and the third field of every paper id
            bad.append(f"期刊 id {j!r} 只能含字母和数字（不能有下划线、空格、连字符）")
        if j in seen:
            bad.append(f"期刊 id {j} 重复")
        seen.add(j)
        if not str(r.get("name") or "").strip():
            bad.append(f"期刊 {j} 缺少 name（期刊全名）")
        if j.upper() == PLACEHOLDER_ID or _PLACEHOLDER_NAME.search(str(r.get("name") or "")):
            bad.append(f"journals.json 里的 {j} 还是初始化时的占位期刊：请换成真实的目标期刊"
                       "（id 用期刊的常用缩写，name 写全名，family 选排版模板族）")
        if not str(r.get("family") or "").strip():
            bad.append(f"期刊 {j} 缺少 family（排版模板族，如 elsevier / ieee / aiaa / article）")
        out.append(r)
    return out, bad


def unanswered(text: str) -> list[str]:
    """Headings of the questionnaire sections of domain.md whose answer line is still blank.  A domain.md that is
    not the questionnaire (no answer lines) gives nothing."""
    out, head, cur = [], "", None
    lines = text.splitlines() + ["## "]
    for ln in lines:
        if ln.startswith("#"):
            if cur is not None and not cur.strip():
                out.append(head or "（开头）")
            head, cur = ln.lstrip("# ").strip(), None
            continue
        m = _ANSWER.match(ln)
        if m:
            cur = (cur or "") + m.group(1)
        elif cur is not None:
            cur += ln
    return out


def check(path, project=None) -> list[str]:
    p = Path(path)
    if not p.is_dir():
        return [f"领域包目录不存在: {p.name}/"]
    out = []
    md = p / "domain.md"
    if not md.is_file():
        out.append("缺少 domain.md（领域说明）")
    else:
        text = md.read_bytes().decode("utf-8-sig", errors="replace")
        blank = unanswered(text)
        if not text.strip():
            out.append("domain.md 是空的")
        elif blank:
            out.append(f"domain.md 的问卷还有 {len(blank)} 个问题没有回答（{'；'.join(blank)}）："
                       "请在“答：”后面写上答案，不知道的写“不确定”，没有的写“无”")
    return out + journals(p)[1]
