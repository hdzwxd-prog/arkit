"""Gates (questions for the user) and holds (a CLI out of quota), both plain files under .arkit/.

Gate file .arkit/gates/<gate_id>.json, gate_id = "<plan>.<step>.<key>":
  {"id", "plan", "step", "key", "status": "pending" | "decided", "title", "question", "options": [...],
   "files": [...], "detail", "t_open", "choice", "note", "t_decided", "auto": bool}
Hold file .arkit/holds/<cli>.json:
  {"cli", "profile", "t", "until" (epoch seconds), "until_text", "why", "plan", "step", "key", "file", "notice_zh"}
A hold stops every new call of that CLI until `until` has passed or the file is removed (release_hold,
`arkit hold release <cli>`).
"""
from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Sequence

from .. import util
from .errors import Paused

_lock = threading.RLock()


def gate_id(plan: str, step: str, key: str) -> str:
    return ".".join(util.safe_name(x) for x in (plan, step, key))


def gate_path(project, gid: str) -> Path:
    return project.state / "gates" / f"{util.safe_name(gid, 200)}.json"


def ask(project, gid: str, *, plan: str, step: str, key: str, title: str, question: str, options: Sequence[str],
        files: Sequence[str] = (), detail: str = "", auto: bool = False) -> str:
    """Return the decided option, or write the gate as pending and raise Paused."""
    options = [str(o) for o in options]
    if not options:
        raise ValueError(f"gate {gid}: at least one option is needed")
    f = gate_path(project, gid)
    with _lock, util.FileLock(str(f) + ".lock", timeout=30):
        g = util.jload(f) or {}
        if g.get("status") == "decided" and g.get("choice") in options:
            return g["choice"]
        g = {"id": gid, "plan": plan, "step": step, "key": key, "status": "pending", "title": title,
             "question": question, "options": options, "files": [str(x) for x in files], "detail": detail,
             "t_open": g.get("t_open") or util.now(), "choice": None, "note": "", "t_decided": None, "auto": False}
        if auto:
            g.update(status="decided", choice=options[0], t_decided=util.now(), auto=True,
                     note="auto_gates: first option taken without asking")
        util.jsave(f, g)
        if auto:
            return options[0]
    raise Paused(f"等待用户决定: {title}（arkit decide {gid} <选项>）", kind="gate", ref=gid)


def decide(project, gid: str, option: str, note: str = "", *, force: bool = False) -> dict:
    """Answer a pending gate. `option` is one of its options, or its 1-based number. Returns the gate record."""
    f = gate_path(project, gid)

    def unknown() -> KeyError:
        known = ", ".join(x["id"] for x in gates(project, status="pending")) or "无"
        return KeyError(f"没有名为 {gid!r} 的待决事项；当前待决: {known}")

    if not f.is_file():  # asked before the lock is taken: a mistyped id must leave no <id>.json.lock behind
        raise unknown()
    with _lock, util.FileLock(str(f) + ".lock", timeout=30):
        g = util.jload(f)
        if not g:
            raise unknown()
        opts = g.get("options") or []
        option = str(option)
        # isdigit() alone is also true for characters such as "²", which int() refuses
        if option not in opts and option.isascii() and option.isdigit() and 1 <= int(option) <= len(opts):
            option = opts[int(option) - 1]
        if option not in opts:
            raise ValueError(f"{gid}: 选项必须是 {' / '.join(opts)} 之一，收到 {option!r}")
        if g.get("status") == "decided" and g.get("choice") != option and not force:
            raise ValueError(f"{gid} 已经决定为 {g.get('choice')!r}（{g.get('t_decided')}），运行可能已经按它往下走了")
        g.update(status="decided", choice=option, note=note or g.get("note") or "", t_decided=util.now(), auto=False)
        util.jsave(f, g)
        return g


def get(project, gid: str) -> dict | None:
    g = util.jload(gate_path(project, gid))
    return g if isinstance(g, dict) else None


def gates(project, plan: str | None = None, status: str | None = None) -> list[dict]:
    """Gate records, oldest first; optionally only one plan's, or only "pending" / "decided"."""
    d = project.state / "gates"
    out = []
    for f in sorted(d.glob("*.json")) if d.is_dir() else []:
        g = util.jload(f)
        if isinstance(g, dict) and g.get("id") and (plan is None or g.get("plan") == plan) \
                and (status is None or g.get("status") == status):
            out.append(g)
    return sorted(out, key=lambda g: g.get("t_open") or "")


# ---------------------------------------------------------------- holds

def hold_path(project, cli: str) -> Path:
    return project.state / "holds" / f"{util.safe_name(cli)}.json"


def get_hold(project, cli: str) -> dict | None:
    """The active hold of a CLI, or None. An expired hold is removed."""
    f = hold_path(project, cli)
    h = util.jload(f)
    if not isinstance(h, dict):
        return None
    if float(h.get("until") or 0) <= time.time():
        release_hold(project, cli)
        return None
    return h


def set_hold(project, cli: str, *, seconds: float, why: str = "", **info) -> dict:
    until = time.time() + seconds
    h = {"cli": cli, "t": util.now(), "until": until,
         "until_text": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(until)), "why": why, **info}
    f = hold_path(project, cli)
    h["file"] = util.rel(f, project.root)
    h["notice_zh"] = (f"{cli} 的额度或速率限制已用尽（{why or '未给出原因'}）。到 {h['until_text']} 之前不再发起新的调用；"
                      f"额度恢复后重新运行 arkit run <plan> 即可从断点继续。若确认额度已恢复，可提前放行："
                      f"arkit hold release {cli}（等同于删除文件 {h['file']}）。")
    util.jsave(f, h)
    return h


def release_hold(project, cli: str) -> bool:
    try:
        hold_path(project, cli).unlink()
        return True
    except OSError:
        return False


def holds(project) -> list[dict]:
    d = project.state / "holds"
    names = [f.stem for f in sorted(d.glob("*.json"))] if d.is_dir() else []
    return [h for h in (get_hold(project, n) for n in names) if h]


def check_hold(project, cli: str) -> None:
    h = get_hold(project, cli)
    if h:
        raise Paused(f"{cli} 处于额度暂停中，到 {h.get('until_text')}：{h.get('why') or ''}", kind="hold", ref=cli)
