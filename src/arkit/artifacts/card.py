"""Artifact kind "card": an idea card, cards/<card_id>.json. Lenient on purpose: a user may write one by hand.

Needed: card_id, title, core (the research question in one paragraph, without a method).
Optional fields are only checked for their shape when present; unknown fields are fine.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

DESC_ZH = ("选题卡片 cards/<card_id>.json：必填 card_id、title、core（一段话说清研究问题，不含解法）；可选 why、adjustable、"
           "baseline_route、related_papers[{title, year, venue, doi?}]、paradigm、direction。可手写，也可由 ideate 能力生成")
ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")


def problems(card, stem: str | None = None) -> list[str]:
    """Problems of a card object (also used by the ideate capability on cards it has not written yet)."""
    if not isinstance(card, dict):
        return ["卡片应是一个 JSON 对象"]
    out = []
    for k in ("card_id", "title", "core"):
        if not isinstance(card.get(k), str) or not card[k].strip():
            out.append(f"缺少必填字段 {k}（非空字符串）")
    cid = card.get("card_id")
    if isinstance(cid, str) and cid.strip():
        if not ID_RE.fullmatch(cid):
            out.append("card_id 只能用字母、数字、下划线、连字符和点")
        elif stem is not None and cid != stem:
            out.append(f"card_id（{cid}）应与文件名（{stem}.json）一致")
    for k in ("why", "baseline_route", "paradigm", "direction"):
        if k in card and card[k] is not None and not isinstance(card[k], str):
            out.append(f"{k} 应是字符串")
    adj = card.get("adjustable")
    if adj is not None and not isinstance(adj, (str, list)):
        out.append("adjustable 应是字符串或列表")
    rp = card.get("related_papers")
    if rp is not None:
        if not isinstance(rp, list):
            out.append("related_papers 应是列表")
        else:
            for i, p in enumerate(rp, 1):
                if not isinstance(p, dict) or not isinstance(p.get("title"), str) or not p["title"].strip():
                    out.append(f"related_papers 第 {i} 项应是带 title 的对象")
    return out


def check(path: Path, project=None) -> list[str]:
    path = Path(path)
    if not path.is_file():
        return [f"找不到卡片文件 {path}"]
    try:
        card = json.loads(path.read_text(encoding="utf-8-sig"))
    except ValueError as e:
        return [f"{path.name} 不是合法 JSON：{e}"]
    return problems(card, path.stem)
