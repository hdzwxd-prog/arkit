"""Per-round deliverable check of a route directory (the orchestrator checks deliverables, never the method)."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

STATE_MAX = 12000
# STATE.md is written in the project language, so the section is recognised in either
FAIL_MARK = re.compile(r"失败机[制理]|failure[ \t_-]+mechanism", re.I)
HEADER = "---\nround: {round}\ntier: 0\nbest_primary: null\npending_hypotheses: 0\nstatus: continue\n---\n"


def _text(p: Path) -> str:
    try:
        return p.read_text(encoding="utf-8-sig", errors="replace").replace("\r\n", "\n")
    except OSError:
        return ""


def _array(p: Path):
    try:
        return json.loads(p.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None


def state_sha(rd: Path) -> str | None:
    try:
        return hashlib.sha256((Path(rd) / "STATE.md").read_bytes()).hexdigest()
    except OSError:
        return None


def check(rd: Path, t0: float, n: int, *, strong: bool = False, prev_patches: int | None = None, sha0: str | None = None) -> dict:
    """t0: start of the round minus slack; n: round number; sha0: STATE.md as it was when the round started. Returns {"err": [...], "hdr": {...}, "journal_last",
    "n_claims", "claim_levels", "claim_status", "n_patches"}. Messages are Chinese: they go back to the route."""
    rd, e = Path(rd), []
    st = rd / "STATE.md"
    if not st.is_file() or st.stat().st_mtime < t0 or (sha0 is not None and state_sha(rd) == sha0):
        e.append("STATE.md 未更新")
    s = _text(st)
    if len(s) > STATE_MAX:
        e.append("STATE.md 超长(%d字符)" % len(s))
    hdr = {}
    m = re.match(r"---\n(.*?)\n---", s, re.S)
    if m:
        for line in m.group(1).splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                hdr[k.strip()] = v.split("#")[0].strip()
    else:
        e.append("STATE.md 缺头部")
    jl = [x for x in _text(rd / "journal.jsonl").splitlines() if x.strip()]
    if len(jl) < n:
        e.append("journal 少于 %d 行" % n)
    last = {}
    try:
        last = json.loads(jl[-1]) if jl else {}
    except ValueError:
        e.append("journal 末行不可解析")
    cl, pa = _array(rd / "claims.json"), _array(rd / "patches.json")
    for name, v in (("claims.json", cl), ("patches.json", pa)):
        if v is None:
            e.append(name + " 不可解析")
        elif not isinstance(v, list):
            e.append(name + " 不是 JSON 数组")
    cl = cl if isinstance(cl, list) else []
    n_pa = len(pa) if isinstance(pa, list) else -1
    if strong:   # guide_strong.md promises that the first two rules are checked
        if not (rd / "work" / f"structure_r{n}.md").is_file():
            e.append(f"缺结构卡 work/structure_r{n}.md")
        if prev_patches is not None and n_pa > max(prev_patches, 0) and not FAIL_MARK.search(s):
            e.append("新增了补丁，但 STATE.md 没有“失败机制”（Failure mechanism）一节")
    return {"err": e, "hdr": hdr, "journal_last": last if isinstance(last, dict) else {},
            "n_claims": len(cl), "claim_levels": [x.get("level") for x in cl if isinstance(x, dict)],
            "claim_status": [x.get("status") for x in cl if isinstance(x, dict)], "n_patches": n_pa}


def init_route(rd: Path, title: str) -> None:
    """idempotent: never overwrites what a route has written"""
    rd = Path(rd)
    for x in ("best", "work"):
        (rd / x).mkdir(parents=True, exist_ok=True)
    init = {"STATE.md": HEADER.format(round=0) + f"# {title}\n\n尚未开始。\n", "journal.jsonl": "",
            "claims.json": "[]\n", "patches.json": "[]\n"}
    for fn, txt in init.items():
        if not (rd / fn).exists():
            (rd / fn).write_text(txt, encoding="utf-8", newline="\n")
