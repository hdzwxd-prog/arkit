"""Background worker of a plan: start detached, attach instead of starting twice, liveness, stop.

.arkit/plans/<plan>/worker.json:
  {"plan", "state": "starting" | "running" | "exited", "pid", "start", "launcher_pid", "launcher_start", "token",
   "t", "t_epoch", "log", "only", "argv"}
`start` is the process start time token of util.proc_start: (pid, start) names one process even after the pid number
was reused. The worker also holds the lock file worker.lock for its whole life, which the OS drops if it dies.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

from .. import util
from ..config import Project, as_project, find_project
from .errors import AlreadyRunning, StepFailed

STARTING_S = 60  # a worker that has not claimed its plan this long after the launch counts as dead


def _dir(project: Project, plan_id: str) -> Path:
    return project.state / "plans" / plan_id


def _wfile(project: Project, plan_id: str) -> Path:
    return _dir(project, plan_id) / "worker.json"


def _update(project: Project, plan_id: str, fn) -> dict:
    f = _wfile(project, plan_id)
    with util.FileLock(str(f) + ".lock", timeout=30):
        w = util.jload(f) or {}
        w = fn(w) or w
        util.jsave(f, w)
        return w


def worker(project, plan_id: str) -> dict:
    """The worker record plus "alive"."""
    project = as_project(project)
    w = util.jload(_wfile(project, plan_id)) or {}
    if not w or w.get("state") == "exited":
        alive = False
    elif w.get("pid"):
        alive = util.pid_alive(w["pid"], w.get("start"))
    elif w.get("launcher_pid"):
        alive = util.pid_alive(w["launcher_pid"], w.get("launcher_start"))
    else:
        alive = time.time() - float(w.get("t_epoch") or 0) < STARTING_S
    return {**w, "alive": bool(alive)}


def alive(project, plan_id: str) -> bool:
    return worker(project, plan_id)["alive"]


def claim(project: Project, plan_id: str) -> dict:
    """Called by the process that executes the plan: record its own pid and start time."""
    def fn(w: dict) -> dict:
        mine = w.get("token") and w.get("token") == os.environ.get("ARKIT_LAUNCH")
        keep = {k: w[k] for k in ("token", "launcher_pid", "launcher_start", "log", "only", "argv") if mine and k in w}
        return {**keep, "plan": plan_id, "state": "running", "pid": os.getpid(),
                "start": util.proc_start(os.getpid()), "t": util.now(), "t_epoch": time.time(),
                "foreground": not mine}
    return _update(project, plan_id, fn)


def unclaim(project: Project, plan_id: str) -> None:
    def fn(w: dict) -> dict:
        if w.get("pid") == os.getpid():
            w.update(state="exited", t1=util.now())
        return w
    try:
        _update(project, plan_id, fn)
    except (OSError, TimeoutError):
        pass


def _spawn(argv: list[str], cwd: Path, env: dict, log_file: Path) -> subprocess.Popen:
    log_file.parent.mkdir(parents=True, exist_ok=True)
    with open(log_file, "ab") as out:
        kw = dict(cwd=str(cwd), env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                  close_fds=True)
        if not util.WINDOWS:
            return subprocess.Popen(argv, start_new_session=True, **kw)
        # CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW. Not DETACHED_PROCESS: that leaves the worker without any
        # console, and then every console child (the venv launcher's real python first of all) opens a visible
        # black window. With CREATE_NO_WINDOW the worker owns a hidden console that its children inherit.
        flags = 0x00000200 | 0x08000000
        try:
            # an agent CLI may run our command inside a job object that ends its children with the command;
            # leave that job so the worker outlives the shell call that started it
            return subprocess.Popen(argv, creationflags=flags | 0x01000000, **kw)  # CREATE_BREAKAWAY_FROM_JOB
        except OSError:
            return subprocess.Popen(argv, creationflags=flags, **kw)


def start(project, plan_id: str, only: str | None = None, *, module: str = "arkit", wait_s: float = 15.0,
          extra_args: tuple = ()) -> dict:
    """Start `python -m <module> _worker <plan>` detached, or attach when a worker of this plan is alive.
    Returns the worker record plus "started" / "attached" and "log" (where its output goes)."""
    project = as_project(project)
    pdir = _dir(project, plan_id)
    pdir.mkdir(parents=True, exist_ok=True)
    log_file = project.state / "logs" / f"{plan_id}.worker.log"
    with util.FileLock(pdir / "start.lock", timeout=60):  # two `arkit run` at once must not both start
        w = worker(project, plan_id)
        if w["alive"]:
            return {**w, "started": False, "attached": True, "log": w.get("log") or str(log_file)}
        token = uuid.uuid4().hex
        exe = sys.executable
        if util.WINDOWS and os.path.basename(exe).lower() == "pythonw.exe":
            exe = os.path.join(os.path.dirname(exe), "python.exe")
        argv = [exe, "-X", "utf8", "-m", module, "_worker", plan_id, *(["--only", only] if only else []),
                *extra_args]
        env = dict(os.environ)
        src = str(Path(__file__).resolve().parents[2])  # so an unpacked, not installed kit also works
        env["PYTHONPATH"] = os.pathsep.join([src] + [p for p in env.get("PYTHONPATH", "").split(os.pathsep) if p])
        env.update(ARKIT_LAUNCH=token, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
        util.jsave(_wfile(project, plan_id), {"plan": plan_id, "state": "starting", "token": token, "pid": None,
                                              "t": util.now(), "t_epoch": time.time(), "log": str(log_file),
                                              "only": only, "argv": argv[1:]})
        proc = _spawn(argv, project.root, env, log_file)

        def launched(w: dict) -> dict:
            if w.get("token") == token:
                w.update(launcher_pid=proc.pid, launcher_start=util.proc_start(proc.pid))
            return w
        _update(project, plan_id, launched)
        # "started" must be true, not hoped for: wait until the worker claimed the plan or ended
        t0 = time.monotonic()
        while time.monotonic() - t0 < wait_s:
            w = util.jload(_wfile(project, plan_id)) or {}
            if (w.get("token") == token and w.get("pid")) or proc.poll() is not None:
                break
            time.sleep(0.1)
        w = worker(project, plan_id)
        rc = proc.poll()
        claimed = w.get("token") == token and bool(w.get("pid"))
        if not claimed and rc is not None:
            _update(project, plan_id, lambda w: w.update(state="exited", t1=util.now(), returncode=rc))
            return {**worker(project, plan_id), "started": False, "attached": False, "log": str(log_file),
                    "returncode": rc, "error": "\n".join(util.tail(log_file, 15))}
        return {**w, "started": True, "attached": False, "log": str(log_file)}


def stop(project, plan_id: str) -> dict:
    """Stop the worker and everything it started (agent CLIs, tools). The plan can be resumed with `arkit run`."""
    project = as_project(project)
    w = worker(project, plan_id)
    pids: list[int] = []
    if w["alive"]:
        if w.get("launcher_pid") and util.pid_alive(w["launcher_pid"], w.get("launcher_start")):
            pids += util.kill_tree(w["launcher_pid"])
        if w.get("pid") and util.pid_alive(w["pid"], w.get("start")):
            pids += util.kill_tree(w["pid"])
    if w:
        _update(project, plan_id, lambda x: x.update(state="exited", stopped=True, t1=util.now()))
    sfile = _dir(project, plan_id) / "state.json"
    st = util.jload(sfile, None, backup=True)
    if isinstance(st, dict) and st.get("status") == "running":
        st["status"] = "stopped"
        st["t1"] = util.now()
        for r in (st.get("steps") or {}).values():
            if r.get("state") == "running":
                r.update(state="pending", interrupted=True)
        util.jsave(sfile, st, backup=True)
    return {"plan_id": plan_id, "was_alive": w["alive"], "stopped": not alive(project, plan_id),
            "pids": sorted(set(pids))}


def worker_main(argv: list[str] | None = None) -> int:
    """Body of `python -m arkit _worker <plan> [--only <step>] [--project <dir>] [--require-approval]`.
    Exit code: 0 done, 3 paused (a gate or a hold waits), 1 failed, 2 not started."""
    from .executor import run_plan
    ap = argparse.ArgumentParser(prog="arkit _worker")
    ap.add_argument("plan")
    ap.add_argument("--only")
    ap.add_argument("--project")
    ap.add_argument("--require-approval", action="store_true")
    a = ap.parse_args(argv)
    util.utf8_console()
    try:
        project = Project(find_project(a.project))
        state = run_plan(project, a.plan, only=a.only, require_approval=a.require_approval)
    except AlreadyRunning as e:
        util.log(str(e))
        return 2
    except (StepFailed, FileNotFoundError, ValueError) as e:
        util.log(f"无法运行计划: {e}")
        return 2
    return {"done": 0, "paused": 3}.get(state["status"], 1)
