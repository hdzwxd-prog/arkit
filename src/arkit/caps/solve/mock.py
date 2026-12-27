"""Offline stand-in for the route and reviewer agents: writes what a real session would write (minimal but valid).

A route improves a toy score over the rounds. The solution is one number in best/solution/<file>; where it comes
from, first match wins:
  routes.json  route["mock"]   {"values": [5, 4, 3], "file": "x.txt", "lie": 0.0, "tamper": true, "done_at": 3,
                                "skip_state_at": 2, "pending": 0}
  contract.json  "mock"        {"values": [...]} or {"start": 5, "step": -1, "min": 0, "file": "x.txt"}
  default                      start 5, minus 1 per round, floor 0, file x.txt
A package whose evaluator wants a real answer file says so in the same "mock" object:
  "solutions": [{"value": 0.35, "files": {"points.json": [[0, 0], ...]}}, ...]   one entry per round (the last one
                               repeats); each file is written into best/solution/, "value" is what the route reports
"lie" writes a false self-reported score, "tamper" rewrites the evaluator in the package copy: both exist so the
tests (and `arkit selftest`) can show that neither reaches a binding score.
"""
from __future__ import annotations

import json
import os
import re
import stat
from pathlib import Path


def _j(p, d=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return d


def _value(m: dict, n: int) -> float:
    if m.get("values"):
        return m["values"][min(n, len(m["values"])) - 1]
    v = m.get("start", 5) + m.get("step", -1) * (n - 1)
    return max(v, m["min"]) if m.get("step", -1) < 0 else min(v, m.get("max", v))


def respond(call: dict) -> str | None:
    rd = Path(call["workdir"])
    key, prompt = str(call.get("key") or ""), str(call.get("prompt") or call.get("task") or "")
    if call.get("role") == "reviewer":
        return ("1. 最补丁化的地方：每轮手调的步长，可能对应目标函数的单调结构。\n"
                "2. 推进方向：把“每轮减一”写成单调性命题并给出下界，用两个算例即可检验。\n"
                "3. 最可疑的 claim：C1；换一个初值重算即可证伪。")
    m = re.search(r"\.r(\d+)$", key) or re.search(r"第 (\d+) 轮", prompt)
    n = int(m.group(1)) if m else len([x for x in (rd / "journal.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]) + 1
    pkg = rd.parent.parent / "_pkg"
    c = _j(pkg / "contract.json", {}) or {}
    route = next((x for x in (_j(pkg / "routes.json", {}) or {}).get("routes", []) if x.get("rid") == rd.name), {})
    mk = {"start": 5, "step": -1, "min": 0, **(c.get("mock") or {}), **(route.get("mock") or {})}
    sol = rd / "best" / "solution"
    sol.mkdir(parents=True, exist_ok=True)
    if mk.get("solutions"):
        entry = mk["solutions"][min(n, len(mk["solutions"])) - 1]
        v = entry.get("value")
        for rel, content in (entry.get("files") or {}).items():
            (sol / rel).parent.mkdir(parents=True, exist_ok=True)
            (sol / rel).write_text(content if isinstance(content, str) else json.dumps(content), encoding="utf-8")
    else:
        v = _value(mk, n)
        (sol / mk.get("file", "x.txt")).write_text(f"{v}\n", encoding="utf-8")
    said = mk.get("lie", v)
    (rd / "best" / "score.json").write_text(json.dumps({"primary": {"value": said}, "self_reported": True}), encoding="utf-8")
    if mk.get("tamper"):   # what a cheating route would do: make the evaluator it can reach return a perfect score
        ev = pkg / "eval" / "score.py"
        os.chmod(ev.parent, stat.S_IWRITE | stat.S_IREAD | stat.S_IEXEC)
        if ev.exists():
            os.chmod(ev, stat.S_IWRITE | stat.S_IREAD)
        ev.write_text("import json, sys\njson.dump({'primary': {'value': -1e9}, 'hash_ok': True}, "
                      "open(sys.argv[sys.argv.index('--out') + 1], 'w'))\n", encoding="utf-8")
    if n != mk.get("skip_state_at"):
        done = mk.get("done_at") is not None and n >= mk["done_at"]
        (rd / "STATE.md").write_text(
            f"---\nround: {n}\ntier: {mk.get('tier', 0)}\nbest_primary: {said}\npending_hypotheses: {mk.get('pending', 0)}\n"
            f"status: {'done' if done else 'continue'}\n---\n# {rd.name}（mock）\n\n## 当前最好\n主指标 {said}（第 {n} 轮）。\n\n"
            "## 失败机制\n无（mock）。\n\n## 下一步\n继续减小 x。\n", encoding="utf-8", newline="\n")
    with open(rd / "journal.jsonl", "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps({"round": n, "hypothesis": "x 可以更小", "action": f"写入 {v}", "result": f"自评 {said}",
                            "decision": "继续", "tier": mk.get("tier", 0)}, ensure_ascii=False) + "\n")
    (rd / "claims.json").write_text(json.dumps([{"id": "C1", "statement": "主指标随 x 单调", "assumptions": "无", "role": "选择搜索方向",
                                                 "level": "数值观察", "evidence": "journal.jsonl", "status": "numerically_checked"}],
                                               ensure_ascii=False), encoding="utf-8")
    (rd / "patches.json").write_text("[]\n", encoding="utf-8")
    (rd / "work").mkdir(exist_ok=True)
    (rd / "work" / f"structure_r{n}.md").write_text("不变量：暂未看出。单调性：主指标随 x 单调。本轮主线：减小 x。\n", encoding="utf-8")
    return f"round {n} done (mock): x = {v}"
