"""Offline stand-in for the five agents of `repro`. It writes the smallest files that pass the same validators a
real run must pass, so the whole pipeline (isolation boxes, freezing, grading, harvest, merge) runs without a
model. Tests steer it with the environment variable ARKIT_MOCK_REPRO, a JSON object:

    {"grades": {"audit": "A", "skeptic": "B"},   grade each grader gives
     "self": "A",                                 the executor's own grade
     "status": {"skeptic": ["refused"]},          statuses a role fails with, one per call, before it succeeds
     "skip": {"repro": 1}}                        calls of a role that end normally but write nothing

The numbers below are made up; lesson 2 repeats a target number on purpose so that the isolation check has
something to reject.
"""
from __future__ import annotations

import json
import os
import struct
import threading
import zlib
from pathlib import Path

from arkit.agents.mock import MockStatus

_LOCK = threading.Lock()
_CALLS: dict[tuple[str, str], int] = {}
TARGET_VALUE, TARGET_ERR = "0.4213", "3.75"

TARGET_MD = f"""# 复现目标（预注册）

论文类型：算法仿真。可行性预判：B。

## T1 主要结果
- 原文表 1：闭环稳态误差为 {TARGET_VALUE}（无量纲），容许相对偏差 10%。
- 判据：独立计算得到的稳态误差与 {TARGET_VALUE} 的相对偏差不超过 10%。

## T2 趋势
- 原文图 3：误差随增益单调下降，增益加倍后误差下降约 {TARGET_ERR} 倍。
- 判据：趋势一致，倍数偏差不超过 20%。
"""


def _cfg() -> dict:
    try:
        d = json.loads(os.environ.get("ARKIT_MOCK_REPRO") or "{}")
        return d if isinstance(d, dict) else {}
    except ValueError:
        return {}


def _put(path: Path, text) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not isinstance(text, (str, bytes)):
        text = json.dumps(text, ensure_ascii=False, indent=1)
    path.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))


def _png() -> bytes:
    """A valid 1x1 PNG, so that anything opening the comparison figure does not choke."""
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"\x00\xff\xff\xff")) + chunk(b"IEND", b""))


def _target(out: Path, box: Path, cfg: dict) -> None:
    _put(out / "target.md", TARGET_MD)
    _put(out / "meta.json", {"tags": ["new:mock-control"], "paper_type": "算法仿真", "feasibility": "B",
                             "substitute": bool(cfg.get("substitute")),
                             "targets": ["T1 稳态误差（表 1）", "T2 误差随增益的趋势（图 3）"]})


def _repro(out: Path, box: Path, cfg: dict) -> None:
    grade = cfg.get("self") or "B"
    _put(out / "code" / "run.py", "# mock reproduction: prints the two numbers the targets ask for\n"
                                  "print({'T1': 0.431, 'T2': 3.6})\n")
    _put(out / "out" / "metrics.json", {"T1": 0.431, "T2": 3.6})
    _put(out / "figs" / "compare_T1.png", _png())
    _put(out / "result.json", {
        "grade": grade, "party": "mock", "wall_minutes": 1,
        "targets": [{"id": "T1", "status": "reproduced", "paper": 0.4213, "ours": 0.431, "rel_err": 0.023},
                    {"id": "T2", "status": "partial", "paper": 3.75, "ours": 3.6, "rel_err": 0.04}],
        "kb_usage": {"cards": [], "lib": [], "helpful": [], "wrong": [], "missing": ""}})
    _put(out / "README.md", "# 复现说明（mock）\n\n## 做了什么\n按 target.md 的两个目标各算了一次，结果在 out/metrics.json。\n\n"
                            "## 批判性评估\nT2 只扫了两个增益点，趋势结论偏弱；没有做随机种子重复。\n")


def _grader(out: Path, box: Path, cfg: dict, lens: str) -> None:
    grade = (cfg.get("grades") or {}).get(lens) or {"audit": "A", "skeptic": "B"}[lens]
    seen = sorted(p.name for p in (box / "inputs").iterdir())
    _put(out / "grade.json", {
        "grade": grade, "lens": lens, "rationale": f"{lens}：T1 在容差内，T2 证据偏弱。",
        "issues": [] if grade == "A" else ["T2 只有两个点"], "self_grade_inflated": False, "kb_misuse": False,
        "checks": [{"what": "读 out/metrics.json 核对 T1", "how": "python -c 'import json; ...'", "result": "一致"}],
        "inputs_seen": seen})


def _harvest(out: Path, box: Path, cfg: dict) -> None:
    lessons = cfg.get("lessons") or [
        {"type": "process", "statement": "趋势类目标至少扫五个参数点再下结论，两个点分不清单调与噪声。",
         "conditions": "目标是“随某参数单调变化”一类的定性结论", "evidence": "README.md 批判性评估；out/metrics.json",
         "relation": "new", "card": "mock-control"},
        {"type": "param_default", "statement": f"这类闭环的稳态误差应当落在 {TARGET_VALUE} 附近，偏离就是实现有错。",
         "conditions": "同类系统", "evidence": "target.md T1", "relation": "new", "card": "mock-control"},
        {"type": "pitfall", "statement": "对照图要用与原文相同的坐标范围，否则并排看不出差别。",
         "conditions": "生成 compare 图时", "evidence": "figs/compare_T1.png", "relation": "new", "card": "mock-control"}]
    _put(out / "lessons.json", {"tags": ["new:mock-control"], "lessons": lessons})


def respond(call: dict) -> str:
    cfg, role, box = _cfg(), call["role"], Path(call["workdir"])
    with _LOCK:
        k = (str(box), role)
        n = _CALLS[k] = _CALLS.get(k, 0) + 1
    fails = (cfg.get("status") or {}).get(role) or []
    if n <= len(fails):
        raise MockStatus(fails[n - 1], f"mock {role} {fails[n - 1]}")
    if n - len(fails) > int((cfg.get("skip") or {}).get(role) or 0):
        out = box / "outputs"
        if role in ("audit", "skeptic"):
            _grader(out, box, cfg, role)
        else:
            {"target": _target, "repro": _repro, "harvest": _harvest}[role](out, box, cfg)
    reply = json.dumps({"ok": True, "role": role})
    if call.get("reply_path"):
        _put(Path(call["reply_path"]), reply)
    return reply
