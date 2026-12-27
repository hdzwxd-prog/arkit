"""Artifact kind `domain_built`: a domain pack with its corpus ingested and its journals profiled."""
from __future__ import annotations

import json
from pathlib import Path

from . import domain as _domain

DESC_ZH = "已构建的领域包：domain + corpus/index.json（每本目标期刊至少 1 篇）+ profiles/<期刊>/profile.md"
KEYS = ("paper_id", "journal", "year", "title", "doi", "cites", "source", "txt", "png", "chars")


def check(path, project=None) -> list[str]:
    p = Path(path)
    out = _domain.check(p, project)
    if out:
        return out
    known = {str(j["id"]) for j in _domain.journals(p)[0]}
    f = p / "corpus" / "index.json"
    if not f.is_file():
        return ["缺少 corpus/index.json：范文还没有入库（运行能力 domain）"]
    try:
        rows = json.loads(f.read_bytes().decode("utf-8-sig"))
    except ValueError as e:
        return [f"corpus/index.json 不是合法的 JSON: {e}"]
    if not isinstance(rows, list) or not rows:
        return ["corpus/index.json 应是一个非空列表（一行一篇论文）"]
    per: dict[str, int] = {}
    for i, r in enumerate(rows):
        if not isinstance(r, dict):
            out.append(f"corpus/index.json 第 {i + 1} 行不是对象")
            continue
        miss = [k for k in KEYS if k not in r]
        if miss:
            out.append(f"corpus/index.json {r.get('paper_id') or f'第 {i + 1} 行'} 缺少字段: {', '.join(miss)}")
            continue
        if (str(r["paper_id"]).split("_") + ["", ""])[2] != str(r["journal"]):
            out.append(f"论文编号 {r['paper_id']} 的第三段应是它的期刊 {r['journal']}")
        if not (p / "corpus" / str(r["txt"])).is_file():
            out.append(f"{r['paper_id']} 的全文文件不存在: corpus/{r['txt']}")
            continue
        per[str(r["journal"])] = per.get(str(r["journal"]), 0) + 1
        if len(out) >= 20:
            return out + ["（问题过多，其余未列出）"]
    ex = p / "exemplars"
    with_pdf = {d.name for d in ex.iterdir() if d.is_dir() and any(x.suffix.lower() == ".pdf" for x in d.iterdir())} \
        if ex.is_dir() else set()
    # a target journal is one the user gave papers for; journals merely listed in journals.json need nothing
    targets = sorted((set(per) | with_pdf) & known)
    for j in sorted(set(per) - known):
        out.append(f"corpus/index.json 里的期刊 {j} 不在 journals.json 中")
    if not targets:
        out.append("没有任何目标期刊：语料里没有 journals.json 所列期刊的论文")
    for j in targets:
        if not per.get(j):
            out.append(f"期刊 {j} 在语料里没有论文（exemplars/{j}/ 下的 PDF 还没有入库）")
        md = p / "profiles" / j / "profile.md"
        if not md.is_file() or not md.read_bytes().strip():
            out.append(f"期刊 {j} 还没有画像: 缺少 profiles/{j}/profile.md")
    return out
