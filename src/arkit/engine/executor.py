"""Plan executor (what `python -m arkit _worker <plan>` runs).

Plan state is .arkit/plans/<plan_id>/state.json:
  {"plan_id", "status": "running" | "paused" | "failed" | "done" | "stopped", "t0", "t1", "pid",
   "steps": {step_id: {"cap", "state": "pending" | "running" | "paused" | "failed" | "done", "t0", "t1",
                       "error", "paused_on": {"kind", "ref", "why"}, "blocked_by": step_id,
                       "summary": {...}, "outputs": {name: path relative to the project},
                       "sig": hash of the step as the plan wrote it (cap, params, inputs),
                       "writes": {name: path} where the step writes (known from its start),
                       "reset": {"t", "why", "archive"}, "budget_over": {"used", "cap"}}}}
Each step's own run state (memoized keys, notes, usage, run.log) is in steps/<step_id>/.

A step is reset (run again from nothing) when the plan now describes it differently than when it ran, when it is
done and named by `--only`, or by `arkit reset`. A reset moves the step's memo directory, its gate files and the
outputs it wrote to archive/<step_id>.<time>/ under the plan's state directory, and resets every step that reads
from it, because a memoized step replays its stored results and would never see the change.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import traceback
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path

from .. import util
from ..config import Project, as_project
from . import gates, ledger
from .errors import AlreadyRunning, Paused, StepFailed
from .run import Run

_PLACE = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")
# which id an input of a given kind carries for output path placeholders
_ID_OF_KIND = {"card": ("card_id", lambda p: p.stem), "problem": ("pid", lambda p: p.name),
               "race": ("pid", lambda p: p.name), "final": ("pid", lambda p: p.parent.name),
               "paper": ("name", lambda p: p.name), "repro": ("paper_id", lambda p: p.name)}


class PlanError(StepFailed):
    """The plan file itself is unusable (unknown step, cycle, missing file)."""


# ---------------------------------------------------------------- plan file

def plan_dir(project: Project, plan_id: str) -> Path:
    return project.state / "plans" / plan_id


def plan_file(project: Project, plan: str | os.PathLike) -> Path:
    """`plan` is a plan id (plans/<id>.json) or a path to a plan file."""
    p = Path(plan)
    for cand in (p, project.root / p, project.root / "plans" / f"{plan}.json"):
        if cand.suffix == ".json" and cand.is_file():
            return cand
    raise PlanError(f"找不到计划 {plan!r}（应在 {project.root / 'plans'} 下，文件名 <plan_id>.json）")


def load_plan(project: Project, plan: str | os.PathLike | dict) -> dict:
    if isinstance(plan, dict):
        p = plan
    else:
        f = plan_file(project, plan)
        p = util.jload(f)
        if not isinstance(p, dict):
            raise PlanError(f"计划文件 {f} 不是合法的 JSON 对象")
        p.setdefault("plan_id", f.stem)
    steps = p.get("steps")
    if not p.get("plan_id") or not isinstance(steps, list) or not steps:
        raise PlanError("计划必须有 plan_id 和至少一个步骤（steps）")
    ids = [s.get("id") for s in steps]
    if any(not i or not s.get("cap") for i, s in zip(ids, steps)) or len(set(ids)) != len(ids):
        raise PlanError("计划里每个步骤都要有互不相同的 id 和 cap")
    for s in steps:
        for d in deps(s):
            if d not in ids or d == s["id"]:
                raise PlanError(f"步骤 {s['id']} 的输入引用了不存在的步骤 {d!r}")
    order(steps)  # raises on a cycle
    return p


def deps(step: dict) -> list[str]:
    """Ids of the steps whose outputs this step reads."""
    out = []
    for src in (step.get("inputs") or {}).values():
        if isinstance(src, dict) and src.get("from"):
            d = str(src["from"]).split(".", 1)[0]
            if d not in out:
                out.append(d)
    return out


def order(steps: list[dict]) -> list[str]:
    """Step ids in an order where every step comes after the steps it reads from."""
    left = {s["id"]: set(deps(s)) for s in steps}
    out: list[str] = []
    while left:
        ready = [i for i, d in left.items() if not (d - set(out))]
        if not ready:
            raise PlanError(f"步骤之间循环依赖: {', '.join(left)}")
        out += ready
        for i in ready:
            del left[i]
    return out


def approval_problem(project: Project, plan: str) -> str | None:
    """None when the plan file carries a valid approval (.arkit/plans/<id>/approval.json holding the sha256 of
    the plan file as approved); else why not."""
    f = plan_file(project, plan)
    pid = (util.jload(f) or {}).get("plan_id") or f.stem
    a = util.jload(plan_dir(project, pid) / "approval.json")
    if not isinstance(a, dict) or not a.get("sha256"):
        return f"计划 {pid} 还没有用户批准（arkit plan approve {pid} --quote \"用户原话\"）"
    if a["sha256"] != util.sha256(f):
        return f"计划 {pid} 在批准之后被改过，需要重新检查并批准"
    return None


# ---------------------------------------------------------------- inputs and outputs of a step

def resolve_params(card: dict, step: dict) -> dict:
    params = {p["name"]: p.get("default") for p in card.get("params") or [] if "name" in p}
    params.update(step.get("params") or {})
    return params


def resolve_outputs(project: Project, card: dict, params: dict, inputs: dict[str, Path], *, step: str = "",
                    plan: str = "") -> dict[str, Path]:
    """Where each declared output goes: the card's `path` with {placeholders} filled from the ids carried by the
    inputs (pid, card_id, name, paper_id by kind; each input's own name), then from params (params win)."""
    kinds = {i.get("name"): i.get("kind") for i in card.get("inputs") or []}
    m: dict[str, str] = {"step": step, "plan": plan}
    for name, p in inputs.items():
        m.setdefault(name, p.stem if p.suffix else p.name)
        if kinds.get(name) in _ID_OF_KIND:
            k, fn = _ID_OF_KIND[kinds[name]]
            m.setdefault(k, fn(p))
    # an empty default (pid = "") must not wipe out the id an input carries
    m.update({k: str(v) for k, v in params.items() if v not in (None, "") and not isinstance(v, (dict, list))})
    out = {}
    for o in card.get("outputs") or []:
        tmpl = o.get("path") or ""
        missing = sorted({k for k in _PLACE.findall(tmpl) if not m.get(k)})
        if not tmpl or missing:
            raise StepFailed(f"步骤 {step}: 输出 {o.get('name')} 的路径 {tmpl!r} 填不出来"
                             + (f"，缺参数 {', '.join(missing)}" if missing else ""))
        out[o["name"]] = project.path(_PLACE.sub(lambda g: m[g.group(1)], tmpl))
    return out


def resolve_inputs(project: Project, card: dict, step: dict, produced: dict[str, dict[str, Path]]) -> dict:
    """Input artifacts of a step by name. `produced` = {step_id: {output name: path}} of the finished steps."""
    spec = {i.get("name"): i for i in card.get("inputs") or []}
    srcs = step.get("inputs") or {}
    sid, out = step["id"], {}
    for name in dict.fromkeys([*spec, *srcs]):
        src = srcs.get(name)
        required = (spec.get(name) or {}).get("required", name in srcs)
        if src is None:
            if required:
                raise StepFailed(f"步骤 {sid}: 必需的输入 {name} 没有给来源")
            continue
        if isinstance(src, str):
            src = {"path": src}
        if src.get("from"):
            dep, _, oname = str(src["from"]).partition(".")
            outs = produced.get(dep)
            if outs is None:
                raise StepFailed(f"步骤 {sid}: 输入 {name} 来自步骤 {dep}，但它还没有完成")
            if oname not in outs:
                raise StepFailed(f"步骤 {sid}: 步骤 {dep} 没有名为 {oname!r} 的输出（有: {', '.join(outs) or '无'}）")
            p = outs[oname]
        elif src.get("path"):
            p = project.path(src["path"])
        elif src.get("user"):
            # {"user": "..."} is a to-do for the user; by run time it must be a path (given as "path", or the text)
            p = project.path(str(src["user"]))
            if not p.exists():
                raise StepFailed(f"步骤 {sid}: 输入 {name} 需要用户先准备好（{src['user']}），"
                                 f"并在计划里把它改成 {{\"path\": \"相对项目的路径\"}}")
        else:
            raise StepFailed(f"步骤 {sid}: 输入 {name} 的来源写法不认识: {src!r}")
        if not p.exists():  # a source the plan names must be there by run time, optional input or not
            raise StepFailed(f"步骤 {sid}: 输入 {name} 不存在: {util.rel(p, project.root)}")
        out[name] = p
    return out


# ---------------------------------------------------------------- reset

def step_sig(step: dict) -> str:
    """Hash of what the plan says about a step. Card defaults are left out on purpose: a kit update that changes
    a default must not throw away finished work."""
    ins = {k: ({"path": v} if isinstance(v, str) else v) for k, v in (step.get("inputs") or {}).items()}
    return util.sha256_text(json.dumps({"cap": step.get("cap"), "params": step.get("params") or {}, "inputs": ins},
                                       sort_keys=True, ensure_ascii=False, default=str))[:16]


def dependants(steps: dict[str, dict], roots) -> list[str]:
    """The given steps and every step that reads from them, directly or not, in plan order."""
    hit = set(roots)
    grew = True
    while grew:
        grew = False
        for sid, s in steps.items():
            if sid not in hit and hit & set(deps(s)):
                hit.add(sid)
                grew = True
    return [sid for sid in steps if sid in hit]


def _inside(p: Path, d: Path) -> bool:
    return p == d or d in p.parents


def _archive_step(project: Project, pid: str, sid: str, rec: dict, protected: list[Path]) -> tuple[str, list[str]]:
    """Move everything a step left behind out of the way: its memo directory, its gates and the outputs it wrote.
    Returns (archive directory relative to the project or "", notes for the log). Nothing is deleted.
    An output is left in place when moving it would take along something the step did not make: a path the plan
    reads as given (`path` / `user` inputs, e.g. the domain pack a capability builds in place) or the output of
    a step that is not being reset."""
    pdir = plan_dir(project, pid)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dest = next(d for d in (pdir / "archive" / f"{util.safe_name(sid)}.{stamp}{'-' + str(k) if k else ''}"
                            for k in range(1000)) if not d.exists())
    moved, notes = 0, []

    def move(src: Path, to: Path) -> None:
        nonlocal moved
        to.parent.mkdir(parents=True, exist_ok=True)
        try:
            util.rename(src, to)
        except OSError as e:
            raise PlanError(f"步骤 {sid} 要重跑，但旧的 {util.rel(src, project.root)} 移不走（{e}）；"
                            f"关掉正在占用它的程序后再运行一次") from None
        moved += 1

    memo = pdir / "steps" / sid
    if memo.exists():
        move(memo, dest / "memo")
    for g in gates.gates(project, plan=pid):
        if g.get("step") == sid:
            gf = gates.gate_path(project, g["id"])
            move(gf, dest / "gates" / gf.name)
            Path(str(gf) + ".lock").unlink(missing_ok=True)
    root, state = project.root.resolve(), project.state.resolve()
    for name, r in {**(rec.get("writes") or {}), **(rec.get("outputs") or {})}.items():
        p = project.path(r).resolve()
        if not p.exists():
            continue  # never written, or already moved inside an enclosing output
        if p == root or root not in p.parents or _inside(p, state):
            notes.append(f"output {name} ({r}) is outside the project's own tree: left in place")
        elif any(_inside(q, p) for q in protected):
            notes.append(f"output {name} ({r}) also holds inputs or another step's results: left in place")
        else:
            move(p, dest / "outputs" / p.relative_to(root))
    return (util.rel(dest, project.root) if moved else ""), notes


def _reset_steps(project: Project, plan: dict, old: dict, why: dict[str, str], log) -> dict[str, dict]:
    """Fresh records for the steps named in `why` ({step id: reason}) after archiving what they left."""
    pid = plan["plan_id"]
    steps = {s["id"]: s for s in plan["steps"]}
    # what the user owns: the paths the plan reads as given, and the places SPEC section 3 leaves to the user
    given = [project.domain.resolve(), *((project.root / d).resolve() for d in ("plans", "notes"))]
    for s in steps.values():
        for src in (s.get("inputs") or {}).values():
            src = {"path": src} if isinstance(src, str) else src if isinstance(src, dict) else {}
            if src.get("path") or src.get("user"):
                given.append(project.path(str(src.get("path") or src["user"])).resolve())
    kept = [project.path(v).resolve() for sid, r in old.items() if sid not in why
            for v in {**(r.get("writes") or {}), **(r.get("outputs") or {})}.values()]
    out = {}
    for sid in steps:
        if sid not in why:
            continue
        rec = old.get(sid) or {}
        arch, notes = _archive_step(project, pid, sid, rec, given + kept)
        had = rec.get("state") not in (None, "pending") or bool(arch)
        out[sid] = {"cap": steps[sid]["cap"], "state": "pending", "sig": step_sig(steps[sid])}
        if had:
            out[sid]["reset"] = {"t": util.now(), "why": why[sid], "archive": arch}
            log(f"step {sid} reset: {why[sid]}" + (f"; what it left is kept in {arch}" if arch else ""))
        for n in notes:
            log(f"step {sid}: {n}")
    return out


def reset_step(project, plan_id, step: str, why: str = "") -> dict:
    """`arkit reset <plan> <step>`: make a step (and every step that reads from it) run again from nothing.
    Returns {"plan_id", "reset": [step ids], "archives": {step id: directory}}. Raises AlreadyRunning while a
    worker holds the plan."""
    project = as_project(project)
    plan = load_plan(project, plan_id)
    pid = plan["plan_id"]
    steps = {s["id"]: s for s in plan["steps"]}
    if step not in steps:
        raise PlanError(f"计划 {pid} 里没有步骤 {step!r}（有: {', '.join(steps)}）")
    pdir = plan_dir(project, pid)
    pdir.mkdir(parents=True, exist_ok=True)
    life = util.FileLock(pdir / "worker.lock")
    if not life.acquire(blocking=False):
        raise AlreadyRunning(f"计划 {pid} 有后台进程在跑，先停下它（arkit stop {pid}）再重置步骤")
    try:
        sfile = pdir / "state.json"
        state = util.jload(sfile, None, backup=True) or {"plan_id": pid, "t0": None, "steps": {}}
        old = state.get("steps") or {}
        log_file = project.state / "logs" / f"{pid}.log"
        ids = dependants(steps, [step])
        fresh = _reset_steps(project, plan, old, {
            sid: (why or "reset by the user") if sid == step else f"reads from {step}, which was reset"
            for sid in ids}, lambda m: util.log(f"[{pid}] {m}", log_file))
        state["steps"] = {**old, **fresh}
        state.update(status="stopped", t1=util.now())
        util.jsave(sfile, state, backup=True)
        return {"plan_id": pid, "reset": ids,
                "archives": {sid: r["reset"]["archive"] for sid, r in fresh.items() if (r.get("reset") or {}).get("archive")}}
    finally:
        life.release()


# ---------------------------------------------------------------- execution

def _exec_step(project: Project, plan: dict, step: dict, produced: dict,
               started=lambda outputs, over=None: None) -> tuple[dict, dict[str, Path]]:
    from .. import artifacts, caps
    pid, sid, cap = plan["plan_id"], step["id"], step["cap"]
    cards = caps.discover()
    if cap not in cards:
        raise StepFailed(f"步骤 {sid}: 没有名为 {cap!r} 的能力（已有: {', '.join(cards) or '无'}）")
    card = cards[cap]
    mod = caps.load(cap)
    params = resolve_params(card, step)
    inputs = resolve_inputs(project, card, step, produced)
    outputs = resolve_outputs(project, card, params, inputs, step=sid, plan=pid)
    started(outputs)
    sdir = plan_dir(project, pid) / "steps" / sid
    # a worker killed in the middle of an atomic write leaves <name>.tmp<pid>_<tid> behind; such a file must not
    # end up in a frozen package, a copy of it, or a deliverable
    for d in dict.fromkeys([sdir, *(p if p.is_dir() else p.parent for p in outputs.values())]):
        if d != project.root:
            util.sweep_tmp(d)
    run = Run(project, cap, sdir, inputs, params, outputs, plan=pid, step=sid,
              card=card, auto_gates=plan.get("auto_gates") or (), budget=plan.get("budget") or {})
    run.check_budget()  # a step never starts on a budget that is already used up
    if hasattr(mod, "check"):
        problems = mod.check(project, inputs, params)
        if problems:
            raise StepFailed(f"步骤 {sid} 的前提不满足: " + "；".join(map(str, problems)))
    run.note(waiting=None)
    summary = mod.run(run)
    bad = []
    for o in card.get("outputs") or []:
        p = outputs[o["name"]]
        if not p.exists():
            bad.append(f"输出 {o['name']} 没有生成: {util.rel(p, project.root)}")
        elif o.get("kind"):
            bad += [f"输出 {o['name']}（{o['kind']}）: {x}" for x in artifacts.check(o["kind"], p, project)]
    if bad:
        raise StepFailed(f"步骤 {sid} 运行结束但产物检查没通过: " + "；".join(bad))
    over = run.budget_over()
    if over:  # crossed inside this step without a gate (parallel calls, or its last call): say so, ask next
        run.log(f"token 预算已超出：计划已用 {over['used']:,}，上限 {over['cap']:,}。"
                f"预算只在两次调用之间检查；下一步开始前会在“预算”关口询问")
        started(outputs, over)
    return (summary if isinstance(summary, dict) else {"result": summary}), outputs


def run_plan(project, plan_id, only: str | None = None, *, require_approval: bool = False,
             max_parallel: int | None = None) -> dict:
    """Run (or resume) a plan in this process and return its state. Steps that are done are skipped; steps whose
    inputs do not depend on each other run in parallel threads. `only` runs that one step: it continues a step
    that is not finished, and runs a finished one again from nothing (a reset, see the module text, which also
    makes the steps that read from it pending again; they are run by the next call without `only`).
    A step the plan now describes differently than when it ran (cap, params, inputs) is reset the same way.
    Raises AlreadyRunning when another worker holds the plan."""
    from . import bg
    project = as_project(project)
    plan = load_plan(project, plan_id)
    pid = plan["plan_id"]
    if require_approval and not isinstance(plan_id, dict):
        why = approval_problem(project, plan_id)
        if why:
            raise PlanError(why)
    steps = {s["id"]: s for s in plan["steps"]}
    if only is not None and only not in steps:
        raise PlanError(f"计划 {pid} 里没有步骤 {only!r}（有: {', '.join(steps)}）")
    pdir = plan_dir(project, pid)
    pdir.mkdir(parents=True, exist_ok=True)
    life = util.FileLock(pdir / "worker.lock")
    if not life.acquire(blocking=False):
        raise AlreadyRunning(f"计划 {pid} 已有一个后台进程在跑（arkit status {pid} 查看，arkit stop {pid} 停止）")
    sfile = pdir / "state.json"
    lock = threading.RLock()
    log_file = project.state / "logs" / f"{pid}.log"
    log = lambda msg: util.log(f"[{pid}] {msg}", log_file)
    try:
        bg.claim(project, pid)
        state = util.jload(sfile, None, backup=True) or {}
        old = state.get("steps") or {}
        state = {"plan_id": pid, "status": "running", "t0": state.get("t0") or util.now(), "t1": None,
                 "pid": os.getpid(), "steps": {}}
        targets = [only] if only else list(steps)
        why: dict[str, str] = {}
        for sid, s in steps.items():
            rec = old.get(sid) or {}
            # a record written before signatures existed counts as unchanged
            if rec and (rec.get("cap") != s["cap"] or rec.get("sig", step_sig(s)) != step_sig(s)):
                why[sid] = "the plan now gives this step another capability, other params or other inputs"
            elif rec.get("state") == "done" and sid == only:
                why[sid] = "run again on request (--only)"
        for sid in dependants(steps, list(why)):
            why.setdefault(sid, "a step it reads from is run again")
        fresh = _reset_steps(project, plan, old, why, log)
        for sid, s in steps.items():
            rec = fresh.get(sid) or old.get(sid) or {}
            if sid in targets and (rec.get("state") != "done" or (not only and not _outputs_exist(project, rec))):
                # start from a clean record: a stale "failed" or "paused" here would block its dependants.
                # A done step whose outputs have disappeared runs again too; it keeps its memo, so only the
                # writing is redone.
                rec = {k: rec[k] for k in ("writes", "reset") if k in rec} | {"state": "pending"}
            elif rec.get("state") == "running":  # left over from a worker that died
                rec.update(state="pending", interrupted=True)
            state["steps"][sid] = {"state": "pending"} | rec | {"cap": s["cap"], "sig": step_sig(s)}

        def save() -> None:
            with lock:
                util.jsave(sfile, state, backup=True)

        def produced() -> dict:
            return {sid: {k: project.path(v) for k, v in (r.get("outputs") or {}).items()}
                    for sid, r in state["steps"].items() if r.get("state") == "done"}

        def work(sid: str) -> None:
            rec = state["steps"][sid]
            def started(outputs: dict, over: dict | None = None) -> None:
                with lock:  # where it writes is on record from the start, so a reset finds half-made outputs too
                    rec["writes"] = {k: util.rel(v, project.root) for k, v in outputs.items()}
                    rec.pop("budget_over", None)
                    if over:
                        rec["budget_over"] = over
                save()

            try:
                summary, outs = _exec_step(project, plan, steps[sid], produced(), started)
                with lock:
                    rec.update(state="done", summary=summary,
                               outputs={k: util.rel(v, project.root) for k, v in outs.items()})
                log(f"step {sid} done")
            except Paused as e:
                with lock:
                    rec.update(state="paused", paused_on={"kind": e.kind, "ref": e.ref, "why": str(e)})
                log(f"step {sid} paused: {e}")
            except KeyboardInterrupt:
                with lock:
                    rec.update(state="pending", interrupted=True)
                raise
            except BaseException as e:
                if not isinstance(e, StepFailed):  # a bug: keep the traceback where the user can send it on
                    util.write_text(pdir / "steps" / sid / "error.txt", traceback.format_exc())
                with lock:
                    rec.update(state="failed", error=f"{type(e).__name__}: {e}" if not isinstance(e, StepFailed)
                               else str(e))
                log(f"step {sid} FAILED: {e}")
            finally:
                with lock:
                    rec["t1"] = util.now()
                save()

        save()
        log(f"worker up (pid {os.getpid()}), steps: {', '.join(targets)}")
        todo = [sid for sid in order(plan["steps"]) if sid in targets and state["steps"][sid]["state"] != "done"]
        running: dict = {}
        with ThreadPoolExecutor(max_workers=max(1, max_parallel or 8)) as ex:
            while todo or running:
                for sid in list(todo):
                    dstate = {d: state["steps"][d]["state"] for d in deps(steps[sid])}
                    block = next((d for d, st in dstate.items()
                                  if st in ("failed", "paused") or state["steps"][d].get("blocked_by")
                                  or (st != "done" and d not in targets)), None)
                    if block:
                        # a step never runs on inputs that were not produced
                        with lock:
                            state["steps"][sid].update(state="pending", blocked_by=block)
                        todo.remove(sid)
                        log(f"step {sid} not started: waits for {block}")
                    elif all(st == "done" for st in dstate.values()) and len(running) < (max_parallel or 8):
                        with lock:
                            rec = state["steps"][sid]
                            for k in ("error", "paused_on", "blocked_by", "interrupted", "t1", "reset"):
                                rec.pop(k, None)
                            rec.update(state="running", t0=util.now())
                        todo.remove(sid)
                        log(f"step {sid} start ({steps[sid]['cap']})")
                        running[ex.submit(work, sid)] = sid
                save()
                if not running:
                    break
                finished, _ = wait(list(running), return_when=FIRST_COMPLETED)
                for f in finished:
                    running.pop(f)
                    f.result()
        states = [r["state"] for r in state["steps"].values()]
        with lock:
            # steps still pending here are blocked or outside --only: the plan is not finished, so it stays paused
            state["status"] = ("failed" if "failed" in states else
                               "done" if all(x == "done" for x in states) else "paused")
            state["t1"] = util.now()
        save()
        log(f"worker end: {state['status']}")
        return state
    except KeyboardInterrupt:
        st = util.jload(sfile) or {}
        st["status"] = "stopped"
        for r in (st.get("steps") or {}).values():
            if r.get("state") == "running":
                r.update(state="pending", interrupted=True)
        util.jsave(sfile, st)
        raise
    finally:
        bg.unclaim(project, pid)
        life.release()


def _outputs_exist(project: Project, rec: dict) -> bool:
    return all(project.path(v).exists() for v in (rec.get("outputs") or {}).values())


# ---------------------------------------------------------------- status

def list_plans(project) -> list[str]:
    """Ids of the plans that have a plan file or a run state."""
    project = as_project(project)
    ids = {f.stem for f in (project.root / "plans").glob("*.json")} if (project.root / "plans").is_dir() else set()
    d = project.state / "plans"
    ids |= {x.name for x in d.iterdir() if (x / "state.json").is_file()} if d.is_dir() else set()
    return sorted(ids)


def plan_status(project, plan_id, log_lines: int = 5) -> dict:
    """What `arkit status` and `arkit next` show for one plan:
    {"plan_id", "goal_zh", "status", "worker": {"alive", "pid", ...}, "t0", "t1",
     "steps": [{"id", "cap", "state", "error", "paused_on", "blocked_by", "interrupted", "changed", "notes", "usage",
                "log": [last lines], "outputs", "summary", "t0", "t1", "resume"}],
     "usage": totals, "gates": [pending gates], "holds": [...], "resume": "arkit run <plan>"}
    status: pending | running | paused | failed | done | stopped (was running, the worker is gone)."""
    from . import bg
    project = as_project(project)
    try:
        plan = load_plan(project, plan_id)
    except PlanError:
        plan = None
    pid = plan["plan_id"] if plan else str(plan_id)
    pdir = plan_dir(project, pid)
    state = util.jload(pdir / "state.json", None, backup=True) or {}
    worker = bg.worker(project, pid)
    status = state.get("status") or "pending"
    if status == "running" and not worker["alive"]:
        status = "stopped"
    recs = state.get("steps") or {}
    ids = [s["id"] for s in plan["steps"]] if plan else list(recs)
    resume = f"arkit run {pid}"
    # a step the plan now describes differently than when it ran (and every step that reads from it) will be
    # reset by the next run: it is shown as pending, never as done, so nobody takes its old outputs as current
    stale: set = set()
    if plan:
        defs = {s["id"]: s for s in plan["steps"]}
        stale = set(dependants(defs, [sid for sid, s in defs.items() if (r := recs.get(sid))
                                      and (r.get("cap") != s["cap"] or r.get("sig", step_sig(s)) != step_sig(s))]))
    steps = []
    for sid in ids:
        rec = dict(recs.get(sid) or {})
        if sid in stale and rec.get("state") not in (None, "pending"):
            rec = {"cap": next(s["cap"] for s in plan["steps"] if s["id"] == sid), "state": "pending", "changed": True}
        rs = util.jload(pdir / "steps" / sid / "state.json", None, backup=True) or {}
        st = rec.get("state") or "pending"
        row = {"id": sid, "cap": rec.get("cap") or next((s["cap"] for s in (plan or {}).get("steps", [])
                                                         if s["id"] == sid), ""),
               "state": st, "notes": rs.get("notes") or {}, "usage": rs.get("usage") or ledger.empty(),
               "log": util.tail(pdir / "steps" / sid / "run.log", log_lines)}
        if st == "running" and not worker["alive"]:
            row.update(state="pending", interrupted=True)
        for k in ("error", "paused_on", "blocked_by", "interrupted", "outputs", "summary", "t0", "t1", "changed"):
            if rec.get(k) is not None:
                row.setdefault(k, rec[k])
        if row["state"] in ("failed", "paused") or row.get("interrupted"):
            row["resume"] = resume
        steps.append(row)
    return {"plan_id": pid, "goal_zh": (plan or {}).get("goal_zh", ""), "status": status, "worker": worker,
            "t0": state.get("t0"), "t1": state.get("t1"), "steps": steps, "usage": ledger.total(project, pid),
            "gates": gates.gates(project, plan=pid, status="pending"), "holds": gates.holds(project),
            "resume": resume}


def run_cap(project, cap: str, inputs: dict | None = None, params: dict | None = None, *, plan: str = "adhoc",
            step: str | None = None, auto_gates=()) -> dict:
    """Run one capability as a one-step plan in this process (tests, demos). `inputs` maps input names to paths
    relative to the project. Returns the plan state; the step record is state["steps"][step]."""
    step = step or cap
    return run_plan(project, {"plan_id": plan, "auto_gates": list(auto_gates),
                              "steps": [{"id": step, "cap": cap, "params": params or {},
                                         "inputs": {k: {"path": str(v)} for k, v in (inputs or {}).items()}}]})
