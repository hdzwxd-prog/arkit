"""Artifact kind "library": <project>/library/ with papers.jsonl (one paper per line)."""
from __future__ import annotations

import json
from pathlib import Path

DESC_ZH = ("文献库目录：papers.jsonl 一行一篇论文（id、title、year、journal、doi、cites，可选 abstract、oa_url、pdf、"
           "in_domain 等）；可手工编写，也可由 lit 能力生成")
REQUIRED = ("id", "title", "year", "journal", "doi", "cites")
MAX_REPORT = 20


def check(path: Path, project=None) -> list[str]:
    path = Path(path)
    f = path / "papers.jsonl" if path.is_dir() else path
    if not f.is_file():
        return [f"缺少 {f}（文献库的论文清单）"]
    out, seen, n = [], set(), 0
    with open(f, encoding="utf-8-sig") as fh:
        for k, line in enumerate(fh, 1):
            if not line.strip():
                continue
            n += 1
            try:
                r = json.loads(line)
            except ValueError as e:
                out.append(f"第 {k} 行不是合法 JSON：{e}")
                continue
            if not isinstance(r, dict):
                out.append(f"第 {k} 行应是一个对象")
                continue
            miss = [x for x in REQUIRED if x not in r]
            if miss:
                out.append(f"第 {k} 行缺字段：{', '.join(miss)}")
                continue
            # a paper without a DOI is allowed (the key must be there, the value may be empty)
            if not str(r["id"]).strip() or not str(r["title"] or "").strip():
                out.append(f"第 {k} 行的 id 或 title 为空")
            if not isinstance(r["year"], int) or isinstance(r["year"], bool):
                out.append(f"第 {k} 行的 year 应是整数")
            if not isinstance(r["cites"], int) or isinstance(r["cites"], bool) or r["cites"] < 0:
                out.append(f"第 {k} 行的 cites 应是非负整数")
            if r["id"] in seen:
                out.append(f"第 {k} 行的 id 重复：{r['id']}")
            seen.add(r["id"])
            if r.get("pdf") and not (f.parent / str(r["pdf"])).is_file():
                out.append(f"第 {k} 行登记的 PDF 不存在：{r['pdf']}")
            if len(out) >= MAX_REPORT:
                return out + ["（问题过多，其余未列出）"]
    if n == 0:
        out.append(f"{f} 是空的")
    return out
