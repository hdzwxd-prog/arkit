"""Offline stand-in for the ideation agents: writes files of the right shape with made-up content.

Switches for tests, read from direction.md: "[mock:bad-first]" makes the first answer faulty (one card
too many) so that the repair turn runs; "[mock:always-bad]" keeps it faulty.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

PARS = ("P1", "P2", "P5", "P6", "P7")


def _load(path: Path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _dump(path: Path, obj) -> None:
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")


def _found(wd: Path, did: str) -> dict:
    cands = _load(wd / "candidates.json", []) or []
    if cands:   # an agent without web access takes its papers from the library candidates
        papers = [{"title": c["title"], "authors": c.get("authors", ""), "venue": c.get("venue") or "mock venue",
                   "year": c.get("year") or 2025, "doi": c.get("doi", ""), "url": "", "tier": "top",
                   "summary": "mock summary", "same_problem_because": "mock reason", "verified_by": "library"}
                  for c in cands[:2]]
        for p in papers:
            if not p["doi"]:
                p["url"] = "https://mock.invalid/" + did
    else:
        papers = [{"title": f"Mock Recent Paper {k} on Direction {did}", "authors": "A. Mock", "venue": "Mock Journal",
                   "year": 2025, "doi": f"10.0000/mock.{did}.{k}", "url": "", "tier": "top", "summary": "mock summary",
                   "same_problem_because": "mock reason", "verified_by": "mock DOI record"} for k in (1, 2)]
    return {"base_paper": "", "problem": f"方向 {did} 的研究问题（模拟）", "papers": papers,
            "search_notes": "mock: nothing was searched or checked online"}


def _map(did: str) -> dict:
    return {"direction_name": f"模拟方向 {did}", "problem_statement": "模拟的问题陈述。",
            "general_dims": [{"id": "G8", "name": "不确定性与扰动", "values_seen": [{"value": "确定性", "papers": ["Mock1"]}]}],
            "specific_dims": [{"name": "模拟专属维度", "name_en": "Mock dimension", "meaning": "模拟",
                               "values_seen": [{"value": "a", "papers": ["Mock1"]}]}],
            "open_cells": [{"change": "G8：确定性改为随机", "application": "模拟", "new_difficulty": "模拟",
                            "already_done": "not found"}],
            "common_structure": "模拟的共同结构。"}


def _cards(did: str, n: int, found: dict) -> list[dict]:
    first = found["papers"][0]
    out = []
    for k in range(1, n + 1):
        par = PARS[(k - 1) % len(PARS)]
        out.append({
            "title": f"Mock Problem {k} of Direction {did} under Random Disturbances",
            "title_local": f"方向 {did} 的模拟选题 {k}", "paradigm": par, "paradigm_name": "",
            "core": f"Mock core problem {k}: keep the published setting of direction {did} and change one assumption.",
            "core_local": f"模拟的核心问题 {k}：保留已发表设定，只改一条假设。",
            "adjustable": [{"aspect": "规模", "suggested": "可以先做小规模"}, {"aspect": "扰动模型", "suggested": "可以先取有界扰动"}],
            "extension_axes": [{"axis": "G8 不确定性与扰动", "from": "确定性", "to": "随机"}] if par == "P1" else [],
            "instances": ["Mock1", "Mock2", "Mock3"] if par == "P2" else [],
            "why": "模拟：谁需要它。", "difficulty": "模拟：难在哪。", "closest_diff": "模拟：与最接近工作的差别。",
            "baseline_route": "模拟：一条已有路线。", "evidence": "模拟", "risk": "模拟",
            "related_papers": [
                {"title": first["title"], "year": first["year"], "venue": first["venue"], "doi": first["doi"],
                 "url": first["url"], "relation": "closest", "verified_by": first["verified_by"]},
                # one paper the agent could not verify: the kit must mark it, not drop or trust it
                {"title": f"Mock Paper Recalled from Memory {k}", "year": 2019, "venue": "Mock Proceedings",
                 "doi": "", "url": "", "relation": "background", "verified_by": ""}]})
    return out


def respond(call: dict) -> str:
    wd, key = Path(call["workdir"]), call["key"]
    part = key.split(":")
    stage, fix = part[0], part[-1] == "fix"
    reply: dict = {"status": "done"}
    if stage == "dims":
        _dump(wd / "general_dims.json", {"dims": _load(wd / "default_dims.json", []), "notes": "mock: default table kept"})
    elif stage == "judge":
        m = re.search(r"batch_\d+\.json", call["task"])
        batch = _load(wd / m.group(0), []) if m else []
        reply = {"results": [{
            "card_id": b["card_id"], "scoop_level": 4, "closest_work": "mock", "delta": "mock delta",
            "scores": {k: {"s": 4 if i == 0 else 3, "why": "mock"} for k in
                       ("significance", "difficulty_reality", "naturalness")},
            "recommendation": "keep" if i == 0 else "revise", "confidence": "low", "biggest_risk": "mock risk"}
            for i, b in enumerate(batch)]}
    else:
        did = part[1]
        role_text = (wd / "roles" / "scout.md").read_text(encoding="utf-8")
        n = int(re.search(r"Generate exactly (\d+) problem cards", role_text).group(1))
        text = (wd / "direction.md").read_text(encoding="utf-8")
        bad = "[mock:always-bad]" in text or ("[mock:bad-first]" in text and not fix)
        found = _load(wd / "found.json") or _load(wd / "out.json", {}).get("found") or _found(wd, did)
        cards = _cards(did, n + (1 if bad and stage in ("scout", "gen") else 0), found)
        if stage == "scout":
            _dump(wd / "out.json", {"direction": did, "found": found, "map": _map(did), "cards": cards})
        elif stage == "find":
            _dump(wd / "found.json", found)
        elif stage == "map":
            _dump(wd / "map.json", _map(did))
        elif stage == "gen":
            _dump(wd / "cards.json", {"cards": cards})
        else:
            raise ValueError(f"mock ideate: unknown key {key}")
        reply.update(papers=len(found["papers"]), cards=len(cards))
    if call.get("reply_path"):
        _dump(Path(call["reply_path"]), reply)
    return json.dumps(reply, ensure_ascii=False)
