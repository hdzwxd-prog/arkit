"""Commands the engine adds to `arkit` (found by arkit.cli through `register`):

    arkit reset <plan> <step>      run a step again from nothing (and every step that reads from it)
    arkit hold                     list the quota holds
    arkit hold release <cli>       lift a hold before its time
"""
from __future__ import annotations

import argparse
import json
import sys

from .. import util
from ..config import Project, find_project
from . import gates
from .errors import AlreadyRunning, StepFailed
from .executor import reset_step


def _project(a) -> Project | None:
    try:
        return Project(find_project(getattr(a, "project", None)))
    except (FileNotFoundError, ValueError) as e:
        print(f"arkit: {e}", file=sys.stderr)
        return None


def _reset(a) -> int:
    util.utf8_console()
    project = _project(a)
    if project is None:
        return 2
    try:
        out = reset_step(project, a.plan, a.step, why="reset by the user (arkit reset)")
    except (AlreadyRunning, StepFailed) as e:
        print(f"arkit: {e}", file=sys.stderr)
        return 2
    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return 0
    pid = out["plan_id"]
    print(f"已重置计划 {pid} 的步骤：{'、'.join(out['reset'])}（{a.step} 以及读取它产物的后续步骤）。")
    for sid, d in out["archives"].items():
        print(f"  {sid} 原来的运行记录、关口答复和产物移到了 {d}（没有删除；确认不要了可以自己删）")
    print(f"这些步骤会从头重跑，已经花掉的 token 不会退回。继续：arkit run {pid}")
    return 0


def _hold(a) -> int:
    util.utf8_console()
    project = _project(a)
    if project is None:
        return 2
    if getattr(a, "hold_cmd", None) == "release":
        if gates.release_hold(project, a.cli):
            print(f"已放行 {a.cli}。继续：arkit run <plan>（额度若其实没有恢复，下一次调用会再次暂停）")
            return 0
        names = "、".join(h["cli"] for h in gates.holds(project)) or "无"
        print(f"arkit: {a.cli} 现在没有额度暂停（当前暂停中的：{names}）", file=sys.stderr)
        return 2
    hs = gates.holds(project)
    if getattr(a, "json", False):
        print(json.dumps(hs, ensure_ascii=False, indent=1))
    elif not hs:
        print("现在没有额度暂停。")
    else:
        for h in hs:
            print(f"{h['cli']}：到 {h.get('until_text')}（{h.get('why') or '未给出原因'}）；"
                  f"提前放行：arkit hold release {h['cli']}")
    return 0


def register(subparsers) -> None:
    p = subparsers.add_parser("reset", help="让某一步从头重跑（旧的运行记录和产物移到归档目录，后续步骤一并重置）")
    p.add_argument("plan")
    p.add_argument("step")
    p.add_argument("--project", metavar="DIR", help="项目目录（默认：从当前目录往上找 arkit.toml）")
    p.add_argument("--json", action="store_true", help="输出 JSON（给智能体读）")
    p.set_defaults(func=_reset)

    p = subparsers.add_parser("hold", help="看额度暂停；hold release <cli> 在确认额度恢复后提前放行")
    p.add_argument("--project", metavar="DIR", help="项目目录（默认：从当前目录往上找 arkit.toml）")
    p.add_argument("--json", action="store_true", help="输出 JSON（给智能体读）")
    p.set_defaults(func=_hold)
    sub = p.add_subparsers(dest="hold_cmd", metavar="release")
    q = sub.add_parser("release", help="删除某个 CLI 的额度暂停")
    q.add_argument("cli", help="claude | codex | agy | mock")
    q.add_argument("--project", metavar="DIR", default=argparse.SUPPRESS, help="项目目录")
    q.set_defaults(func=_hold)
