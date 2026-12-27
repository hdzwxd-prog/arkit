"""Script checks of what the ideation agents write (the source checked these by eye or not at all)."""
from __future__ import annotations

import re

PARADIGMS = {"P1": ("问题定义延拓", "problem-definition extension"),
             "P2": ("一类问题的统一表述", "unifying formulation for a problem class"),
             "P5": ("保证要求升级", "guarantee upgrade"),
             "P6": ("机理与极限", "mechanism or limit"),
             "P7": ("评价与基准", "evaluation and benchmark")}
# a title that names its method is a method topic, not a problem
METHOD_WORDS = re.compile(r"\b(via|based on|using|by means of|through an?|with an? (?:novel|new|improved))\b", re.I)
FOUND_PAPER = ("title", "venue", "year", "summary", "same_problem_because")
MAP_KEYS = ("problem_statement", "general_dims", "specific_dims", "open_cells", "common_structure")
CARD_TEXT = ("title", "core", "paradigm")


def paradigm_of(card: dict) -> str:
    return str(card.get("paradigm") or "").strip()[:2].upper()


def has_ref(p: dict) -> bool:
    return bool(str(p.get("doi") or "").strip() or str(p.get("url") or "").strip())


def found_problems(found) -> list[str]:
    if not isinstance(found, dict) or not isinstance(found.get("papers"), list):
        return ["found must be an object with a list `papers`"]
    out = [f"found.{k} is missing" for k in ("problem", "search_notes") if not isinstance(found.get(k), str)]
    for i, p in enumerate(found["papers"], 1):
        if not isinstance(p, dict):
            out.append(f"found.papers[{i}] is not an object")
            continue
        # verified_by may be "" (the agent admits it could not verify), but the key must be there
        miss = [k for k in FOUND_PAPER if p.get(k) in (None, "")] + ([] if "verified_by" in p else ["verified_by"])
        if miss:
            out.append(f"found.papers[{i}] lacks {', '.join(miss)}")
        if not has_ref(p):
            out.append(f"found.papers[{i}] has neither doi nor url")
    return out


def map_problems(m) -> list[str]:
    if not isinstance(m, dict):
        return ["map must be an object"]
    out = [f"map.{k} is missing" for k in MAP_KEYS if k not in m]
    for k in ("general_dims", "specific_dims", "open_cells"):
        if k in m and not isinstance(m[k], list):
            out.append(f"map.{k} must be a list")
    return out


def cards_problems(cards, n: int | None = None) -> list[str]:
    """Faults that make a card unusable; style faults are warnings (card_warnings)."""
    if not isinstance(cards, list) or not cards:
        return ["cards must be a non-empty list"]
    out = [] if n is None or len(cards) == n else [f"expected exactly {n} cards, found {len(cards)}"]
    for i, c in enumerate(cards, 1):
        if not isinstance(c, dict):
            out.append(f"cards[{i}] is not an object")
            continue
        miss = [k for k in CARD_TEXT if not isinstance(c.get(k), str) or not c[k].strip()]
        if miss:
            out.append(f"cards[{i}] lacks {', '.join(miss)}")
        elif paradigm_of(c) not in PARADIGMS:
            out.append(f"cards[{i}].paradigm must be one of {' '.join(PARADIGMS)} (a method-level paradigm is not a problem)")
        if not isinstance(c.get("related_papers"), list):
            out.append(f"cards[{i}].related_papers must be a list")
        elif any(not isinstance(p, dict) or not str(p.get("title") or "").strip() for p in c["related_papers"]):
            out.append(f"cards[{i}].related_papers entries need a title")
    return out


def record_problems(rec, n: int | None = None) -> list[str]:
    if not isinstance(rec, dict):
        return ["the record must be one JSON object {direction, found, map, cards}"]
    return found_problems(rec.get("found")) + map_problems(rec.get("map")) + cards_problems(rec.get("cards"), n)


def card_warnings(card: dict) -> list[str]:
    """Plain-word remarks shown to the user next to the card (Chinese first)."""
    out, title, par = [], card.get("title") or "", paradigm_of(card)
    if len(title.split()) > 16:
        out.append(f"标题偏长（{len(title.split())} 个词）")
    if ":" in title or "：" in title or "?" in title or "？" in title:
        out.append("标题带冒号或问号")
    if METHOD_WORDS.search(title):
        out.append("标题里出现了方法（题目应只定义问题）")
    if par == "P1" and not card.get("extension_axes"):
        out.append("P1 卡没有写明延拓的维度（从什么到什么）")
    if par == "P2" and len(card.get("instances") or []) < 3:
        out.append("P2 卡覆盖的已发表问题不足 3 个")
    adj = card.get("adjustable")
    if not isinstance(adj, list) or len(adj) < 2:
        out.append("可放宽的设定（adjustable）少于 2 项")
    rp = card.get("related_papers") or []
    if not rp:
        out.append("没有列出相关论文")
    bad = sum(1 for p in rp if not p.get("verified"))
    if bad:
        out.append(f"{bad} 篇相关论文未核实")
    return out
