"""The `arkit` command line (SPEC section 10). Also reachable as `python -m arkit`.

Built-in commands live here; any module `arkit.<pkg>.cli` or `arkit.caps.<id>.cli` that exposes
`register(subparsers)` adds its own (its parser sets `func`, called with the parsed args, returning an exit code).
Exit codes: 0 ok, 1 the thing checked or run is not ok, 2 could not start (bad arguments, no project, no approval).
"""
from __future__ import annotations

import argparse
import importlib
import importlib.util
import json
import os
import pkgutil
import sys
from pathlib import Path
from typing import Any

from . import __version__
from . import plan as planmod

PLUGIN_ERRORS: list[str] = []   # sub-command modules that failed to load; `arkit doctor` shows them


class CliError(Exception):
    """A message for the user (Chinese) and exit code 2."""


# ----------------------------------------------------------------------------------------------- helpers

def _utf8() -> None:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError, OSError):
            pass


def _out(obj: Any) -> None:
    # ASCII only: a caller that decodes the pipe with a legacy code page (stock zh-CN PowerShell: cp936) would
    # otherwise lose the quote that follows a multi-byte character and get invalid JSON
    print(json.dumps(obj, ensure_ascii=True, indent=1, default=str))


def _project(args: Any = None):
    from .config import Project, find_project
    start = getattr(args, "project", None)
    try:
        return Project(find_project(start))
    except FileNotFoundError as e:
        raise CliError(str(e)) from None
    except ValueError as e:
        raise CliError(str(e)) from None


def _plan_file(project, ref: str) -> Path:
    try:
        return planmod.locate(project.root, ref)
    except planmod.PlanError as e:
        raise CliError(str(e)) from None


def _tok(n: float | int | None) -> str:
    n = n or 0
    return f"{n / 1e6:.2f}M" if n >= 1e6 else f"{n / 1e3:.1f}k" if n >= 1e3 else str(int(n))


STATE_ZH = {"pending": "未开始", "running": "运行中", "paused": "等待中", "failed": "失败", "done": "完成",
            "stopped": "已停止"}


# ----------------------------------------------------------------------------------------------- doctor, init

def cmd_doctor(a) -> int:
    from . import doctor
    report = doctor.run(live=a.live)
    if PLUGIN_ERRORS:
        report["items"].append({"id": "plugins", "label_zh": "子命令模块", "status": "warn",
                                "detail": "；".join(PLUGIN_ERRORS), "fix_zh": "这些子命令不可用；把这段文字交给维护者"})
    if a.json:
        _out(report)
    else:
        print(doctor.render(report))
    return 0 if report["ok"] else 1


def cmd_init(a) -> int:
    from . import project as proj
    try:
        r = proj.init(Path(a.dir), domain=Path(a.domain) if a.domain else None, agent=a.agent,
                      language=a.language, name=a.name, force=a.force)
    except ValueError as e:
        raise CliError(str(e)) from None
    if a.json:
        _out(r)
        return 0
    print(f"项目已就绪：{r['root']}")
    print(f"  {r['remark_zh']}")
    print(f"  新写入 {len(r['created'])} 个文件" + (f"，保留已有的 {len(r['kept'])} 个（没有覆盖）" if r["kept"] else ""))
    for k in r["kept"]:
        if k in proj.GUIDE_FILES:
            print(f"  注意：{k} 已存在且不是 arkit 生成的，没有覆盖；向导说明没有写进去（加 --force 覆盖）")
    print("下一步：")
    print(f"  1. 在这个目录里打开你的智能体 CLI（它会自动读到 AGENTS.md / CLAUDE.md / GEMINI.md），直接说你想做什么")
    print(f"  2. 调用方式（不依赖 PATH）：{r['arkit']}")
    return 0


# ----------------------------------------------------------------------------------------------- caps, kinds, check

def _card_text(c: dict) -> str:
    L = [f"{c.get('id')}  {c.get('title_zh', '')}  ({c.get('title_en', '')})"]
    if "_error" in c:
        return L[0] + f"\n  card.json 读不出来：{c['_error']}"
    for label, key in (("能做", "does_zh"), ("不能做", "cannot_zh"), ("前提", "preconditions_zh")):
        if c.get(key):
            L.append(f"  {label}：")
            L += [f"    - {x}" for x in c[key]]
    for label, key in (("输入", "inputs"), ("产出", "outputs")):
        if c.get(key):
            L.append(f"  {label}：")
            for i in c[key]:
                req = "" if key == "outputs" else ("  必需" if i.get("required") else "  可选")
                where = f"  -> {i['path']}" if i.get("path") else ""
                L.append(f"    - {i.get('name')} [{i.get('kind')}]{req}{where}  {i.get('desc_zh', '')}")
    if c.get("params"):
        L.append("  参数：")
        L += [f"    - {p.get('name')} ({p.get('type', '?')}, 默认 {json.dumps(p.get('default'), ensure_ascii=False)})  "
              f"{p.get('desc_zh', '')}" for p in c["params"]]
    if c.get("gates"):
        L.append("  需要用户决定的关口：")
        L += [f"    - {g.get('id')}: {g.get('what_zh', '')}（{g.get('when_zh', '')}）" for g in c["gates"]]
    if c.get("roles"):
        L.append("  角色：")
        L += [f"    - {r.get('role')} (tier {r.get('tier')}, access {r.get('access')})  {r.get('what_zh', '')}"
              for r in c["roles"]]
    cost = c.get("cost") or {}
    L.append(f"  花费：{_cost_text(c)}" + (f"；随 {cost['scales_with_zh']} 增长" if cost.get("scales_with_zh") else ""))
    if cost.get("basis_zh"):
        L.append(f"    依据：{cost['basis_zh']}")
    needs = c.get("needs") or {}
    L.append(f"  需要：权限 {needs.get('agent_access', '?')}；联网 {'是' if needs.get('network') else '否'}；"
             f"工具 {', '.join(needs.get('tools') or []) or '无'}；Python 包 {', '.join(map(str, needs.get('python_extras') or [])) or '无'}")
    L.append(f"  可断点续跑：{'是' if c.get('resumable') else '否'}"
             + ("；花费很小，可不经批准运行" if c.get("approval") == "optional" else ""))
    return "\n".join(L)


def _cost_text(c: dict) -> str:
    cost = c.get("cost") or {}
    tok = f"{_tok(cost['tokens'][0])}–{_tok(cost['tokens'][1])} token" if isinstance(cost.get("tokens"), list) else "token 未实测"
    hrs = f"{cost['hours'][0]}–{cost['hours'][1]} 小时" if isinstance(cost.get("hours"), list) else "时长未实测"
    return f"{tok}，{hrs}"


def _user_supplied(card: dict, cards: dict[str, dict]) -> list[str]:
    """Required inputs of a kind no other capability produces: only the user can bring them."""
    out = []
    for i in card.get("inputs") or []:
        kind = i.get("kind")
        ok = {kind, *planmod.KIND_ACCEPTS.get(kind, ())}
        made = any(o.get("kind") in ok for cid, c in cards.items() if cid != card.get("id")
                   for o in c.get("outputs") or [])
        if i.get("required") and not made:
            out.append(str(kind or i.get("name")))
    return out


def cmd_caps(a) -> int:
    cards = planmod.load_cards()
    if a.id:
        if a.id not in cards:
            raise CliError(f"没有叫 “{a.id}” 的能力；可用的有：{', '.join(sorted(cards)) or '（无）'}")
        c = planmod.public_card(cards[a.id])
        _out(c) if a.json else print(_card_text(c))
        return 0
    if a.json:
        _out([planmod.public_card(c) for _, c in sorted(cards.items())])
        return 0
    if not cards:
        print("没有任何能力（安装不完整？运行 arkit doctor）")
        return 1
    print(f"共 {len(cards)} 个能力（arkit caps <id> 看详情，--json 给智能体读；输入里方括号表示可选）：\n")
    for cid, c in sorted(cards.items()):
        ins = ", ".join(n if i.get("required") else f"[{n}]" for i in c.get("inputs") or []
                        for n in [str(i.get("kind") or i.get("name"))]) or "无"
        outs = ", ".join(f"{o.get('kind')}" for o in c.get("outputs") or []) or "无"
        print(f"  {cid:<10} {c.get('title_zh', '')}    输入: {ins}  →  产出: {outs}")
        gates = ", ".join(str(g.get("id")) for g in c.get("gates") or []) or "无"
        own = ", ".join(_user_supplied(c, cards)) or "无"
        print(f"             花费: {_cost_text(c)}  |  要用户决定的关口: {gates}  |  必须由用户自备的输入: {own}")
        for line in (c.get("does_zh") or [])[:2]:
            print(f"             · {line}")
    return 0


def cmd_kinds(a) -> int:
    from . import artifacts
    kinds = artifacts.kinds()
    kinds = kinds if isinstance(kinds, dict) else {k: "" for k in kinds}
    if a.json:
        _out(kinds)
    else:
        for k, desc in kinds.items():
            print(f"  {k:<14} {desc}")
    return 0


def cmd_check(a) -> int:
    from . import artifacts
    try:
        project = _project(a)
    except CliError:
        project = None  # a checker works on a bare path too
    path = Path(a.path)
    if not path.is_absolute() and not path.exists() and project is not None:
        path = project.root / a.path
    problems = list(artifacts.check(a.kind, path, project) or [])
    if a.json:
        _out({"kind": a.kind, "path": str(path), "ok": not problems, "problems": problems})
    elif problems:
        print(f"{path} 不是合格的 {a.kind}（{len(problems)} 个问题）：")
        for p in problems:
            print(f"  - {p}")
    else:
        print(f"{path} 是合格的 {a.kind}")
    return 1 if problems else 0


# ----------------------------------------------------------------------------------------------- plan

def cmd_plan(a) -> int:
    if not getattr(a, "plan_cmd", None):
        a.plan_parser.print_help()
        return 2
    project = _project(a)
    f = _plan_file(project, a.plan)
    try:
        if a.plan_cmd == "check":
            res = planmod.check(project.root, f, config=project.config)
            _out(res) if a.json else print(planmod.render(res, planmod.approval_state(project.root, f)))
            return 0 if res["ok"] else 1
        if a.plan_cmd == "approve":
            rec = planmod.approve(project.root, f, a.quote, allow_auto_gates=a.allow_auto_gates,
                                  config=project.config)
            if a.json:
                _out(rec)
            else:
                print(f"已记录批准：计划 {rec['plan_id']}（sha256 {rec['sha256'][:12]}…）\n  用户原话：“{rec['quote']}”")
                if rec.get("auto_gates"):
                    print(f"  注意：这次批准包含不问用户的关口（auto_gates：{'、'.join(rec['auto_gates'])}），它们会自动选第一个选项")
                if rec.get("history"):
                    h = rec["history"][-1]
                    print(f"  这是第 {len(rec['history']) + 1} 次批准；上一次（{h.get('approved_at')}）的原话是“{h.get('quote')}”，"
                          "已保留在记录的 history 里")
                if rec["todos_open"]:
                    print(f"  还有 {rec['todos_open']} 项要用户准备的东西没到位，到位后才能运行（arkit plan show {rec['plan_id']}）")
                print(f"  启动：arkit run {rec['plan_id']}")
            return 0
        # show: the stored check when it still describes this file, else a fresh one (not written)
        stored = planmod.plan_dir(project.root, planmod.load(f)["plan_id"]) / "check.json"
        res = None
        if stored.is_file():
            try:
                res = json.loads(stored.read_text(encoding="utf-8"))
            except ValueError:
                res = None
        fresh = res is None or res.get("plan_sha256") != planmod.sha256_file(f)
        if fresh:
            res = planmod.check(project.root, f, config=project.config, write=False)
        st = planmod.approval_state(project.root, f)
        if a.json:
            _out({"plan": planmod.load(f), "check": res, "approval": st, "check_is_stored": not fresh})
        else:
            print(planmod.render(res, st))
            if fresh:
                print("（以上是现在重新检查的结果，没有保存；arkit plan check 会保存）")
        return 0
    except planmod.PlanError as e:
        raise CliError(str(e)) from None


# ----------------------------------------------------------------------------------------------- run and friends

def _runnable(project, f: Path) -> dict:
    try:
        return planmod.require_runnable(project.root, f, config=project.config)
    except planmod.PlanError as e:
        raise CliError(str(e)) from None


def _start(project, plan_id: str, only: str | None, needs_approval: bool) -> tuple[int, str]:
    """Start or attach to the background worker; (exit code, text)."""
    from . import engine
    w = engine.bg.start(project, plan_id, only, extra_args=("--require-approval",) if needs_approval else ())
    log = w.get("log") or ""
    if w.get("attached"):
        return 0, f"计划 {plan_id} 已经有后台进程在跑（pid {w.get('pid') or w.get('launcher_pid')}），没有重复启动。"
    if not w.get("started"):
        return 1, f"后台进程没能启动（退出码 {w.get('returncode')}）：\n{w.get('error') or ''}\n日志：{log}"
    return 0, (f"计划 {plan_id} 已在后台启动（pid {w.get('pid') or w.get('launcher_pid')}）；关掉这个窗口不影响它。\n"
               f"  看进度：arkit status {plan_id}\n  看有什么等你处理：arkit next\n  日志：{log}")


def _all_done(st: dict) -> bool:
    """The run state says "done" for the steps it ran; a plan that gained a step since is not finished."""
    return st["status"] == "done" and all(s["state"] == "done" for s in st["steps"])


def cmd_run(a) -> int:
    from . import engine
    project = _project(a)
    f = _plan_file(project, a.plan)
    res = _runnable(project, f)
    pid = res["plan_id"]
    if a.only and a.only not in [s["id"] for s in res["steps"]]:
        raise CliError(f"计划 {pid} 里没有步骤 “{a.only}”")
    if not a.foreground:
        if not a.only and _all_done(engine.plan_status(project, pid, log_lines=0)):
            print(f"计划 {pid} 的步骤已经全部完成，没有要跑的。看成果：arkit next；重跑某一步：arkit run {pid} --only <步骤>")
            return 0
        rc, text = _start(project, pid, a.only, res["needs_approval"])
        print(text)
        return rc
    try:
        state = engine.run_plan(project, pid, only=a.only, require_approval=res["needs_approval"])
    except engine.AlreadyRunning as e:
        raise CliError(str(e)) from None
    except engine.StepFailed as e:
        raise CliError(f"无法运行计划：{e}") from None
    print(_status_text(engine.plan_status(project, pid)))
    return {"done": 0, "paused": 3}.get(state["status"], 1)


def cmd_worker(a) -> int:
    """Hidden: the detached process `arkit run` starts. It re-verifies the approval itself, so calling it by hand
    is no way around `arkit plan approve`."""
    from . import engine
    project = _project(a)
    f = _plan_file(project, a.plan)
    try:
        why = planmod.worker_refusal(project.root, f)
    except planmod.PlanError as e:
        why = str(e)
    if why:
        print(f"arkit _worker: {why}", file=sys.stderr)
        return 2
    argv = [planmod.load(f)["plan_id"], "--project", str(project.root)]
    if a.only:
        argv += ["--only", a.only]
    if a.require_approval:
        argv.append("--require-approval")
    return engine.worker_main(argv)


def _step_line(s: dict) -> list[str]:
    u = s.get("usage") or {}
    # the engine keeps an interrupted step as "pending" (it will run again); "not started" would mislead a reader
    state = "已中断" if s.get("interrupted") else STATE_ZH.get(s["state"], s["state"])
    L = [f"  {s['id']:<10} {s.get('cap', ''):<10} {state}"
         + (f"   {_tok(u.get('effective'))} token / {u.get('calls', 0)} 次调用" if u.get("calls") else "")]
    notes = {k: v for k, v in (s.get("notes") or {}).items() if v not in (None, "")}
    if notes:
        L.append("      " + "  ".join(f"{k}={v}" for k, v in notes.items()))
    if s.get("interrupted"):
        L.append("      上次运行被中断，可继续：" + (s.get("resume") or ""))
    if s.get("changed"):
        L.append("      计划里这一步（或它读取的上游步骤）在上次运行之后改过：下次运行会从头重跑，旧产物移到存档")
    if s.get("blocked_by"):
        L.append(f"      等步骤 {s['blocked_by']} 先完成")
    if s.get("paused_on"):
        L.append(f"      等待：{s['paused_on'].get('why', '')}")
    if s.get("error"):
        L.append(f"      错误：{s['error']}")
    for line in (s.get("log") or [])[-3:]:
        L.append(f"      | {line}")
    return L


def _status_text(st: dict) -> str:
    w = st.get("worker") or {}
    head = f"计划 {st['plan_id']}：{STATE_ZH.get(st['status'], st['status'])}"
    if st["status"] == "done" and not _all_done(st):
        head = f"计划 {st['plan_id']}：上次运行已完成，之后计划里加了或改了步骤，还没跑（arkit run {st['plan_id']} 接着跑）"
    head += f"（后台进程 pid {w.get('pid')}）" if w.get("alive") else "（没有后台进程在跑）"
    L = [head]
    if st.get("goal_zh"):
        L.append(f"  目标：{st['goal_zh']}")
    for s in st["steps"]:
        L += _step_line(s)
    u = st.get("usage") or {}
    if u.get("calls"):
        L.append(f"  合计：{_tok(u.get('effective'))} token（{u['calls']} 次调用）")
    return "\n".join(L)


def _plan_ids(project, ref: str | None) -> list[str]:
    from . import engine
    if ref:
        return [planmod.load(_plan_file(project, ref))["plan_id"]]
    return engine.list_plans(project)


def cmd_status(a) -> int:
    from . import engine
    project = _project(a)
    sts = [engine.plan_status(project, pid) for pid in _plan_ids(project, a.plan)]
    if a.json:
        _out(sts[0] if a.plan else sts)
    elif not sts:
        print("这个项目还没有任何计划（plans/ 是空的）。")
    else:
        print("\n\n".join(_status_text(s) for s in sts))
    return 0


NEXT_KEYS = ("gates", "holds", "failures", "stopped_by_user", "resumable", "needs_fix", "waiting_for_files",
             "changed_since_approval", "awaiting_approval", "ready_to_run", "running", "deliverables")


def _budget_stop(project, pid: str) -> dict | None:
    """The budget gate of this plan the user answered with "stop", if any (the latest)."""
    from . import engine
    stops = [g for g in engine.list_gates(project, plan=pid, status="decided")
             if g.get("step") == "_plan" and str(g.get("key") or "").startswith("budget.") and g.get("choice") == "stop"]
    return stops[-1] if stops else None


def _classify_plan(project, pid: str, detect: dict | None) -> tuple[str, dict]:
    """Where a plan that is not running stands before `arkit run` could start it: (key of NEXT_KEYS, entry).
    It runs the same check `arkit plan check` runs (nothing is saved), so what `next` says is what
    `approve` and `run` will do."""
    show = f"arkit plan show {pid}"
    try:
        f = planmod.locate(project.root, pid)
        state = planmod.approval_state(project.root, f)
        res = planmod.check(project.root, f, config=project.config, detect=detect, write=False)
    except planmod.PlanError as e:
        return "needs_fix", {"plan": pid, "errors": [str(e)], "show": show}
    approved = state["state"] == "approved" or not res["needs_approval"]
    if res["errors"]:
        return "needs_fix", {"plan": pid, "errors": [e["msg_zh"] for e in res["errors"]], "show": show,
                             "check": f"arkit plan check {pid}"}
    if res["todos"]:
        return "waiting_for_files", {"plan": pid, "todos": [t["what_zh"] for t in res["todos"]],
                                     "approved": approved, "show": show}
    if approved:
        return "ready_to_run", {"plan": pid, "run": f"arkit run {pid}"}
    if state["state"] == "changed":
        return "changed_since_approval", {"plan": pid, "why_zh": "批准后计划被改过，需要把改动讲给用户并重新批准",
                                          "show": show}
    return "awaiting_approval", {"plan": pid, "why_zh": "检查已通过，还没有用户批准", "show": show}


def _mock_steps(project, pid: str) -> set[str]:
    """Steps of a plan that have a role played by the mock CLI: what they wrote is synthetic and is labelled so
    wherever `arkit next` shows it (one wording for the whole kit: arkit.agents.mock)."""
    from .agents import mock
    try:
        plan = planmod.load(planmod.locate(project.root, pid))
        cards = planmod.load_cards()
    except Exception:
        return set()
    profiles = project.config.get("agents") or {}
    out = set()
    for s in plan.get("steps") or []:
        card = cards.get(s.get("cap")) if isinstance(s, dict) else None
        for r in (card or {}).get("roles") or []:
            name = planmod.role_profile(project.config, s["cap"], r.get("role"))
            if mock.is_mock(profiles.get(name) or {"cli": name}):
                out.add(s.get("id"))
    return out


def collect_next(project) -> dict:
    """Everything that waits for the user, across all plans."""
    from . import engine
    from .agents import mock
    out: dict = {k: [] for k in NEXT_KEYS}
    mocked: dict[str, set] = {}
    is_mock = lambda pid, sid: sid in mocked.setdefault(pid, _mock_steps(project, pid))  # noqa: E731
    for g in engine.list_gates(project, status="pending"):
        e = {k: g.get(k) for k in ("id", "plan", "step", "title", "question", "options", "files", "detail", "t_open")}
        if is_mock(str(g.get("plan")), g.get("step")):
            e.update(title=mock.stamp(str(e.get("title") or "")), mock=True)
        out["gates"].append(e | {"decide": f"arkit decide {g.get('id')} <选项或序号>"})
    for h in engine.holds(project):
        out["holds"].append({k: h.get(k) for k in ("cli", "until_text", "why", "plan", "step", "notice_zh")})
    detect: list = []   # the CLI probe, made once and only if some plan has to be classified

    def probed() -> dict | None:
        if not detect:
            pairs = tuple(sorted(p for p in planmod.config_pairs(project.config) if p[0] != "mock"))
            try:
                detect.append(planmod._default_detect(project.root, pairs) if pairs else {})
            except Exception:
                detect.append(None)   # check() then probes itself and reports why it could not
        return detect[0]

    for pid in engine.list_plans(project):
        st = engine.plan_status(project, pid)
        alive = (st.get("worker") or {}).get("alive")
        resume = st.get("resume") or f"arkit run {pid}"
        started = any(s["state"] != "pending" or s.get("interrupted") for s in st["steps"]) or st.get("t0")
        extended = st["status"] == "done" and not _all_done(st)   # finished, then the plan gained steps
        try:
            changed = planmod.approval_state(project.root, planmod.locate(project.root, pid))["state"] == "changed"
        except planmod.PlanError:
            changed = False   # no plan file any more (only run state is left): nothing to approve
        if alive:
            out["running"].append({"plan": pid, "steps": {s["id"]: s["state"] for s in st["steps"]}})
        stop = _budget_stop(project, pid)
        failed = [s for s in st["steps"] if s["state"] == "failed"]
        for s in failed:
            if stop and "预算" in str(s.get("error") or ""):
                # not a failure to repair: the user said stop, and running again only repeats that answer
                out["stopped_by_user"].append({
                    "plan": pid, "step": s["id"], "cap": s.get("cap"), "gate": stop.get("id"),
                    "why_zh": s.get("error"),
                    "how_zh": (f"这是用户在预算关口选的“停止”，不是故障；arkit run {pid} 只会得到同样的结果。要继续有两条路："
                               f"用户同意再给一份预算 → arkit decide {stop.get('id')} continue --force；"
                               f"或把计划 budget.tokens_max 提高到已用量以上 → arkit plan check {pid} → 用户重新批准 → arkit run {pid}")})
                continue
            out["failures"].append({"plan": pid, "step": s["id"], "cap": s.get("cap"), "error": s.get("error"),
                                    "log": (s.get("log") or [])[-5:],
                                    "log_file": f".arkit/plans/{pid}/steps/{s['id']}/run.log", "resume": resume})
        if started and not alive and st["status"] != "done" and not changed:
            waiting_gate = any(g["plan"] == pid for g in out["gates"])
            if not waiting_gate and not failed:
                why = ("额度暂停，恢复后继续" if any((s.get("paused_on") or {}).get("kind") == "hold" for s in st["steps"])
                       else "上次运行被中断或已停止" if st["status"] in ("stopped", "running") or
                       any(s.get("interrupted") for s in st["steps"]) else "关口已答复，等待继续")
                out["resumable"].append({"plan": pid, "why_zh": why, "resume": resume})
        if not alive and (not started or extended or changed):
            key, entry = _classify_plan(project, pid, probed())
            if extended:
                entry["note_zh"] = "上次运行已完成；计划里有新加的或改过的、还没跑的步骤"
            elif started:
                entry["note_zh"] = "这个计划已经跑过；改动后的计划要重新检查、批准才会继续"
            out[key].append(entry)
        if st["status"] == "done":
            outs = [{"step": s["id"], "cap": s.get("cap"), "name": n, "path": p}
                    | ({"mock": True, "note": mock.MARK} if is_mock(pid, s["id"]) else {})
                    for s in st["steps"] for n, p in (s.get("outputs") or {}).items()]
            out["deliverables"].append({"plan": pid, "goal_zh": st.get("goal_zh"), "finished": st.get("t1"),
                                        "outputs": outs, "tokens": (st.get("usage") or {}).get("effective"),
                                        "complete": not extended})
    out["nothing"] = not any(out[k] for k in NEXT_KEYS)
    return out


def _next_text(n: dict) -> str:
    L: list[str] = []
    note = lambda x: f"（{x['note_zh']}）" if x.get("note_zh") else ""  # noqa: E731
    if n["gates"]:
        L.append(f"等你决定（{len(n['gates'])} 项）：")
        for g in n["gates"]:
            L.append(f"  [{g['id']}] {g.get('title')}")
            L.append(f"      问题：{g.get('question')}")
            for i, o in enumerate(g.get("options") or [], 1):
                L.append(f"      {i}. {o}")
            if g.get("files"):
                L.append("      先看这些文件：" + "，".join(g["files"]))
            if g.get("detail"):
                L.append(f"      说明：{g['detail']}")
            L.append(f"      答复：{g['decide']}")
    if n["holds"]:
        L.append("额度暂停：")
        L += [f"  {h.get('cli')}：{h.get('notice_zh') or h.get('why')}" for h in n["holds"]]
    if n["failures"]:
        L.append(f"失败的步骤（{len(n['failures'])} 个）：")
        for x in n["failures"]:
            L.append(f"  {x['plan']} / {x['step']}（{x.get('cap')}）：{x.get('error')}")
            L += [f"      | {line}" for line in x.get("log") or []]
            L.append(f"      日志：{x['log_file']}    修好后继续：{x['resume']}")
    if n["stopped_by_user"]:
        L.append("用户在预算关口选择了停止：")
        for x in n["stopped_by_user"]:
            L.append(f"  {x['plan']} / {x['step']}（{x.get('cap')}）：{x.get('why_zh')}")
            L.append(f"      {x['how_zh']}")
    if n["resumable"]:
        L.append("可以继续的计划：")
        L += [f"  {x['plan']}：{x['why_zh']}    {x['resume']}" for x in n["resumable"]]
    if n["needs_fix"]:
        L.append("没有通过检查的计划（先修好，现在不能请用户批准）：")
        for x in n["needs_fix"]:
            L.append(f"  {x['plan']}：{len(x['errors'])} 个错误{note(x)}    {x['show']}")
            L += [f"      - {e}" for e in x["errors"][:3]]
    if n["waiting_for_files"]:
        L.append("等用户把文件准备好的计划（到位之前不能运行）：")
        for x in n["waiting_for_files"]:
            L.append(f"  {x['plan']}（{'已批准' if x['approved'] else '还没有批准'}）{note(x)}    {x['show']}")
            L += [f"      - {t}" for t in x["todos"]]
    if n["changed_since_approval"]:
        L.append("批准之后被改过的计划（要重新批准）：")
        L += [f"  {x['plan']}：{x['why_zh']}{note(x)}    {x['show']}" for x in n["changed_since_approval"]]
    if n["awaiting_approval"]:
        L.append("等用户批准的计划：")
        L += [f"  {x['plan']}：{x['why_zh']}{note(x)}    {x['show']}" for x in n["awaiting_approval"]]
    if n["ready_to_run"]:
        L.append("可以启动的计划（已批准，或不需要批准）：")
        L += [f"  {x['plan']}{note(x)}    {x['run']}" for x in n["ready_to_run"]]
    if n["running"]:
        L.append("正在后台运行：")
        L += [f"  {x['plan']}：" + "，".join(f"{k} {STATE_ZH.get(v, v)}" for k, v in x["steps"].items())
              for x in n["running"]]
    if n["deliverables"]:
        L.append("已完成的成果：")
        for d in n["deliverables"]:
            L.append(f"  {d['plan']}：{d.get('goal_zh') or ''}（用了 {_tok(d.get('tokens'))} token）"
                     + ("" if d.get("complete", True) else "  [计划里还有没跑的新步骤]"))
            L += [f"      {o['name']}: {o['path']}" + (f"  [{o['note']}：模拟运行，内容是合成的，不是结果]" if o.get("mock") else "")
                  for o in d["outputs"]]
    return "\n".join(L) if L else "现在没有等你处理的事，也没有在跑的计划。"


def cmd_next(a) -> int:
    n = collect_next(_project(a))
    _out(n) if a.json else print(_next_text(n))
    return 0


def cmd_decide(a) -> int:
    from . import engine
    project = _project(a)
    known = engine.list_gates(project)
    if a.gate_id not in [g.get("id") for g in known]:
        # asked here, before the engine takes the gate's lock: a mistyped id must leave no file behind
        pending = ", ".join(g["id"] for g in known if g.get("status") == "pending") or "无"
        raise CliError(f"没有名为 {a.gate_id!r} 的待决事项；当前待决: {pending}")
    try:
        g = engine.decide(project, a.gate_id, a.option, a.note or "", force=a.force)
    except (KeyError, ValueError) as e:
        raise CliError(str(e.args[0]) if e.args else str(e)) from None
    out: dict = {"gate": g["id"], "choice": g["choice"], "plan": g.get("plan"), "resumed": False, "message": ""}
    print_lines = [f"已记录：{g['id']} = {g['choice']}"]
    rc = 0
    if a.no_run:
        out["message"] = f"没有自动继续（--no-run）；继续：arkit run {g.get('plan')}"
    else:
        try:
            f = planmod.locate(project.root, g.get("plan") or "")
            res = planmod.require_runnable(project.root, f, config=project.config)
            if engine.bg.alive(project, res["plan_id"]):
                out["message"] = (f"计划 {res['plan_id']} 的后台进程还在跑别的步骤；它结束后运行 "
                                  f"arkit run {res['plan_id']}，这一步才会接着做")
            else:
                rc, out["message"] = _start(project, res["plan_id"], None, res["needs_approval"])
                out["resumed"] = rc == 0
        except planmod.PlanError as e:
            rc, out["message"] = 2, f"答复已记录，但没能继续运行：{e}"
    if a.json:
        _out(out)
    else:
        print("\n".join(print_lines + [out["message"]]))
    return rc


def cmd_stop(a) -> int:
    from . import engine
    project = _project(a)
    pid = planmod.load(_plan_file(project, a.plan))["plan_id"]
    r = engine.bg.stop(project, pid)
    if a.json:
        _out(r)
    elif not r.get("was_alive"):
        print(f"计划 {pid} 没有后台进程在跑。")
    elif r.get("stopped"):
        print(f"已停止计划 {pid} 的后台进程及其子进程（{len(r.get('pids') or [])} 个）。进度保留；继续：arkit run {pid}")
    else:
        print(f"没能停掉计划 {pid} 的后台进程，请再试一次或手动结束 pid {r.get('pids')}")
    return 0 if r.get("stopped", True) else 1


def cmd_usage(a) -> int:
    from . import engine
    project = _project(a)
    pid = planmod.load(_plan_file(project, a.plan))["plan_id"] if a.plan else None
    rows = engine.usage_table(project, pid)
    total = engine.usage_total(project, pid)
    if a.json:
        _out({"plan": pid, "rows": rows, "total": total})
        return 0
    if not rows:
        print("还没有任何智能体调用记录。")
        return 0
    print(f"{'计划':<12}{'步骤':<10}{'角色':<16}{'调用':>5}{'输入':>10}{'缓存写':>10}{'缓存读':>10}{'输出':>10}{'折算':>10}")
    for r in [*rows, {"plan": "合计", "step": "", "role": "", **total}]:
        print(f"{str(r.get('plan', '')):<14}{str(r.get('step', '')):<12}{str(r.get('role', '')):<18}{r.get('calls', 0):>5}"
              f"{_tok(r.get('input')):>12}{_tok(r.get('cache_create')):>12}{_tok(r.get('cache_read')):>12}"
              f"{_tok(r.get('output')):>12}{_tok(r.get('effective')):>12}")
    print("折算 = 输入 + 缓存写 + 0.1 × 缓存读 + 输出（预算按它计）")
    if total.get("cost_usd"):
        print(f"CLI 自报的费用合计：${total['cost_usd']:.2f}（只有部分 CLI 会报）")
    return 0


# ----------------------------------------------------------------------------------------------- parser

def _plugins(sub) -> None:
    """Let `arkit.<pkg>.cli` and `arkit.caps.<id>.cli` add their commands. One broken module costs its own
    commands only, never the command line."""
    import arkit
    names: list[str] = []
    for m in pkgutil.iter_modules(arkit.__path__):
        if m.ispkg and m.name != "caps":
            names.append(f"arkit.{m.name}.cli")
    try:
        from . import caps
        for base in caps.__path__:
            b = Path(base)
            for d in sorted(b.iterdir()) if b.is_dir() else []:
                if (d / "cli.py").is_file() and d.name.isidentifier():
                    names.append(f"arkit.caps.{d.name}.cli")
    except Exception as e:
        PLUGIN_ERRORS.append(f"arkit.caps: {type(e).__name__}: {e}")
    for name in names:
        try:
            if importlib.util.find_spec(name) is None:
                continue
            reg = getattr(importlib.import_module(name), "register", None)
            if callable(reg):
                reg(sub)
        except Exception as e:
            PLUGIN_ERRORS.append(f"{name}: {type(e).__name__}: {e}")


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="arkit", description="arkit (AutoResearch Kit)：把一个可计算的研究问题做成经过检验的结果和论文草稿。",
        epilog="第一次用：arkit doctor → arkit selftest → arkit init <目录>，然后在项目目录里打开你的智能体 CLI。")
    ap.add_argument("--version", action="version", version=f"arkit {__version__}")
    sub = ap.add_subparsers(dest="cmd", metavar="<command>")

    def add(name: str, func, help_: str | None, **kw):
        p = sub.add_parser(name, help=help_, **({} if help_ else {"add_help": True}), **kw)
        p.set_defaults(func=func)
        return p

    def in_project(p, json_=True):
        p.add_argument("--project", metavar="DIR", help="项目目录（默认：从当前目录往上找 arkit.toml）")
        if json_:
            p.add_argument("--json", action="store_true", help="输出 JSON（给智能体读）")

    p = add("doctor", cmd_doctor, "这台机器有什么：Python、智能体 CLI、LaTeX、可选包、磁盘")
    p.add_argument("--json", action="store_true", help="输出 JSON")
    p.add_argument("--live", action="store_true", help="对每个智能体配置做一次很小的真实调用（会用到一点额度）")

    p = add("init", cmd_init, "新建（或刷新）一个项目目录")
    p.add_argument("dir")
    p.add_argument("--domain", metavar="DIR", help="复制一个现成的领域包到 domain/")
    p.add_argument("--agent", choices=["claude", "codex", "agy", "mock"], help="默认用哪个智能体 CLI（默认：自动探测）")
    p.add_argument("--language", default="zh", help="写给用户看的说明用什么语言（默认 zh）")
    p.add_argument("--name", help="项目名（默认：目录名）")
    p.add_argument("--force", action="store_true", help="覆盖不是 arkit 生成的 AGENTS.md / CLAUDE.md / GEMINI.md")
    p.add_argument("--json", action="store_true")

    p = add("caps", cmd_caps, "能力卡片：系统能做什么、不能做什么、要什么、花多少")
    p.add_argument("id", nargs="?")
    p.add_argument("--json", action="store_true")

    p = add("kinds", cmd_kinds, "产物类型一览")
    p.add_argument("--json", action="store_true")

    p = add("check", cmd_check, "检查一个路径是不是某种合格的产物")
    p.add_argument("kind")
    p.add_argument("path")
    in_project(p)

    p = add("plan", cmd_plan, "计划：检查 / 批准 / 查看")
    p.set_defaults(plan_parser=p)
    ps = p.add_subparsers(dest="plan_cmd", metavar="check|approve|show")
    for name, help_ in (("check", "检查计划并保存结果（步骤、花费、关口、待办、错误）"),
                        ("approve", "记录用户的批准（绑定计划文件当前内容的 sha256）"),
                        ("show", "查看计划、检查结果和批准状态")):
        q = ps.add_parser(name, help=help_)
        q.add_argument("plan", help="plan_id 或计划文件路径")
        if name == "approve":
            q.add_argument("--quote", required=True, help="用户同意时的原话，原样填写")
            q.add_argument("--allow-auto-gates", action="store_true",
                           help="计划的 auto_gates 非空时必须加：表示用户明确说过这些关口不用问他（原话写进 --quote）")
        in_project(q)

    p = add("run", cmd_run, "在后台启动（或继续）一个已批准的计划")
    p.add_argument("plan")
    p.add_argument("--foreground", action="store_true", help="在当前进程里跑，不放后台")
    p.add_argument("--only", metavar="STEP", help="只跑这一步（已完成也重跑）")
    in_project(p, json_=False)

    p = add("status", cmd_status, "各计划各步骤的进度、用量和最近日志")
    p.add_argument("plan", nargs="?")
    in_project(p)

    p = add("next", cmd_next, "现在有什么在等用户：关口、暂停、失败、成果")
    in_project(p)

    p = add("decide", cmd_decide, "答复一个关口，然后自动继续运行")
    p.add_argument("gate_id")
    p.add_argument("option", help="选项原文，或它的序号（从 1 起）")
    p.add_argument("--note", help="用户的原话或补充说明")
    p.add_argument("--no-run", action="store_true", help="只记录答复，不自动继续")
    p.add_argument("--force", action="store_true", help="改写一个已经答复过的关口")
    in_project(p)

    p = add("stop", cmd_stop, "停止一个计划的后台进程（进度保留）")
    p.add_argument("plan")
    in_project(p)

    p = add("usage", cmd_usage, "token 用量表：按步骤和角色")
    p.add_argument("plan", nargs="?")
    in_project(p)

    p = sub.add_parser("_worker", add_help=False)   # hidden: no help line, so it does not show in `arkit -h`
    p.add_argument("plan")
    p.add_argument("--only")
    p.add_argument("--project")
    p.add_argument("--require-approval", action="store_true")
    p.set_defaults(func=cmd_worker)

    _plugins(sub)
    # argparse lists every sub-command in the usage line; keep the hidden one out of it
    sub.metavar = "{" + ",".join(n for n in sub.choices if not n.startswith("_")) + "}"
    return ap


def main(argv: list[str] | None = None) -> int:
    _utf8()
    ap = build_parser()
    a = ap.parse_args(argv)
    func = getattr(a, "func", None)
    if func is None:
        ap.print_help()
        return 2
    try:
        return int(func(a) or 0)
    except CliError as e:
        print(f"arkit: {e}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("arkit: 已中断", file=sys.stderr)
        return 130
    except BrokenPipeError:
        return 0
    except OSError as e:
        # a directory that cannot be written, a full disk, a file held by another program: one line, no traceback
        verb = "无法写入" if isinstance(e, PermissionError) else "文件操作失败"
        where = e.filename or e.filename2 or ""
        print(f"arkit: {verb} {where}: {e.strerror or e}".replace("  ", " "), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
