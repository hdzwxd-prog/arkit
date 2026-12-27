"""`arkit selftest` and `arkit demo`: the two acceptance commands of an install.

selftest  offline: a temporary project made from the toy example, every role on the mock CLI, every gate automatic,
          plan build -> solve -> finalize -> write (then every other installed capability on its own), each output
          checked with arkit.artifacts.check.  No network, no login, no LaTeX.  Exit 0 = the install is sound.
demo      the same toy project with a REAL agent profile on its cheap tier and minimal bounds, to prove that the
          agent CLI works end to end; prints the measured tokens and time.

Both drive the kit only through what docs/SPEC.md fixes: the `arkit plan check|approve` and `arkit run --foreground`
commands, the capability cards (`arkit/caps/<id>/card.json`), the plan file, and `arkit.artifacts.check`.  Nothing
of another module is imported at load time, so `python -m arkit.examples.cli selftest` still reports clearly when
the rest of the install is broken.  Standard library only.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import tomllib
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOY = HERE / "toy"
SRC = HERE.parents[1]                     # the directory that holds the arkit package (works uninstalled, from a zip)
CHAIN = ("build", "solve", "finalize", "write")
EXTRAS_FIRST = ("domain", "lit", "ideate", "repro")   # run in this order so that a later one can use an earlier output
TIERS = ("strong", "standard", "cheap")
TOY_IDS = {"pid": "toy", "name": "toy", "card_id": "toy", "paper_id": "toy"}
JOURNAL = "TOYJ"
# Where each artifact kind lives in a project (SPEC section 8); used when a card output names no path and to find
# the toy project's own artifacts as plan inputs.
KIND_PATH = {"card": "cards/{card_id}.json", "domain": "domain", "domain_built": "domain", "library": "library",
             "problem": "problems/{pid}", "race": "runs/{pid}", "final": "runs/{pid}/final", "paper": "papers/{name}",
             "repro": "repro/{paper_id}", "kb": "domain/kb"}
# Parameters offered to each capability; only those its card declares are put into the plan.
SELFTEST_PARAMS = {"build": {"pid": "toyb"}, "write": {"journal": JOURNAL, "name": "toyb"},
                   "repro": {"paper_id": "toy", "paper": "sources/toy_note.txt"}}
# With no project configuration at hand, `demo --agent <cli>` uses the cheap tier that a new project would get: it is
# read from the project template, the one place of the kit where model names are written (SPEC: none in code).
KNOWN_CLIS = ("claude", "codex", "agy", "mock")
CONFIG_TEMPLATE = HERE.parent / "project" / "arkit.toml.tmpl"
ACCOUNT_DEFAULT = {"model": "", "effort": "low"}    # empty model = whatever the account uses by default


def builtin_cheap(name: str) -> dict:
    """The cheap tier of profile `name` in the project template; the account default if it cannot be read."""
    try:
        agents = tomllib.loads(CONFIG_TEMPLATE.read_text(encoding="utf-8")).get("agents") or {}
        tier = ((agents.get(name) or {}).get("tiers") or {}).get("cheap")
    except (OSError, ValueError):
        tier = None
    return {**ACCOUNT_DEFAULT, **tier} if isinstance(tier, dict) else dict(ACCOUNT_DEFAULT)


_NOWIN = {"creationflags": 0x08000000} if os.name == "nt" else {}    # CREATE_NO_WINDOW


class Fail(Exception):
    """One step failed; `where` goes on the final line, `detail` is printed above it."""

    def __init__(self, where: str, detail: str = ""):
        super().__init__(where)
        self.where, self.detail = where, detail


def _load(p: Path):
    return json.loads(Path(p).read_text(encoding="utf-8"))


def _dump(p: Path, obj) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    os.replace(tmp, p)


def _tail(text: str, n: int = 25) -> str:
    return "\n".join(text.strip().splitlines()[-n:])


# ---------------------------------------------------------------------------------------------------- processes

def _job(pid: int):
    """Windows: put the process into a new job object, so that it and everything it starts later can be ended at
    once.  -> a function that ends them, or None when the job could not be made (the caller falls back to taskkill,
    which takes seconds and is missing on restricted accounts)."""
    try:
        import ctypes
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateJobObjectW.restype = k.OpenProcess.restype = ctypes.c_void_p
        k.OpenProcess.argtypes = (ctypes.c_uint, ctypes.c_int, ctypes.c_uint)
        k.AssignProcessToJobObject.argtypes = (ctypes.c_void_p, ctypes.c_void_p)
        k.TerminateJobObject.argtypes = (ctypes.c_void_p, ctypes.c_uint)
        k.CloseHandle.argtypes = (ctypes.c_void_p,)
        job = k.CreateJobObjectW(None, None)
        proc = k.OpenProcess(0x0100 | 0x0001, 0, pid)          # PROCESS_SET_QUOTA | PROCESS_TERMINATE
        ok = bool(job and proc and k.AssignProcessToJobObject(job, proc))
        if proc:
            k.CloseHandle(proc)
        return (lambda: k.TerminateJobObject(job, 1)) if ok else None
    except (OSError, AttributeError):
        return None


class _Proc:
    """A child whose output goes to a file, not a pipe: a detached grandchild that inherits a pipe would keep
    communicate() waiting, and a full pipe would block a child we are only polling."""

    def __init__(self, argv, cwd: Path, env: dict):
        self._log = tempfile.TemporaryFile()
        kw = ({"creationflags": 0x08000000 | 0x00000200} if os.name == "nt"      # NO_WINDOW | NEW_PROCESS_GROUP
              else {"start_new_session": True})
        self.p = subprocess.Popen([str(a) for a in argv], cwd=str(cwd), env=env, stdin=subprocess.DEVNULL,
                                  stdout=self._log, stderr=subprocess.STDOUT, **kw)
        self._job = _job(self.p.pid) if os.name == "nt" else None

    def poll(self):
        return self.p.poll()

    def wait(self, timeout: float):
        """-> return code, or None when the time ran out (the whole process tree is then killed)."""
        try:
            return self.p.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            self.kill()
            return None

    def kill(self) -> None:
        """Kill the whole tree: a run that outlives its parent would keep writing into the project."""
        if self.p.poll() is None:
            try:
                if self._job:                                  # instant, and needs no helper program
                    self._job()
                    self.p.wait(timeout=5)
                elif os.name != "nt":
                    os.killpg(self.p.pid, signal.SIGKILL)
            except (OSError, subprocess.SubprocessError):
                pass
        if self.p.poll() is None:
            try:
                if os.name == "nt":
                    subprocess.run(["taskkill", "/F", "/T", "/PID", str(self.p.pid)], capture_output=True,
                                   timeout=30, **_NOWIN)
                self.p.kill()              # taskkill is missing on restricted accounts: at least the child itself
            except (OSError, subprocess.SubprocessError):
                pass
        try:
            self.p.wait(timeout=30)
        except subprocess.TimeoutExpired:
            pass

    def output(self) -> str:
        self._log.seek(0)
        return self._log.read().decode("utf-8", errors="replace")


class Kit:
    """The part of arkit these commands rely on.  Tests replace it with a stub."""

    argv: tuple = (sys.executable, "-m", "arkit")

    def cards(self) -> dict:
        """Installed capability cards by id, read from arkit/caps/<id>/card.json (no capability code is imported)."""
        import importlib.util
        try:
            spec = importlib.util.find_spec("arkit.caps")
        except (ImportError, ValueError):
            spec = None
        out = {}
        for d in (spec.submodule_search_locations if spec else None) or ():
            for f in sorted(Path(d).glob("*/card.json")):
                try:
                    out[f.parent.name] = _load(f)
                except (OSError, ValueError) as e:
                    raise Fail(f"card {f.parent.name}", f"{f}: {e}") from None
        return out

    def check(self, kind: str, path: Path) -> list:
        from arkit import artifacts
        return list(artifacts.check(kind, path))

    def spawn(self, project: Path, args) -> _Proc:
        env = dict(os.environ)
        env["PYTHONPATH"] = os.pathsep.join(x for x in (str(SRC), env.get("PYTHONPATH", "")) if x)
        env["PYTHONUTF8"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        env.update(getattr(self, "extra_env", None) or {})
        return _Proc([*self.argv, *args], project, env)


# ------------------------------------------------------------------------------------------------ toy evaluator

def score(pkg: Path, tier, solution: Path, python: str = sys.executable) -> dict:
    """Run the package's frozen evaluator the binding way (-I, argv list, fresh output file) and return its JSON,
    plus "_rc" and "_err".  The solution directory is only read."""
    with tempfile.TemporaryDirectory(prefix="arkit_score_") as d:
        out = Path(d) / "score.json"
        p = subprocess.run([python, "-I", str(Path(pkg) / "eval" / "score.py"), "--tier", str(tier),
                            "--solution", str(solution), "--out", str(out)],
                           capture_output=True, timeout=300, stdin=subprocess.DEVNULL, **_NOWIN)
        try:
            res = _load(out)
        except (OSError, ValueError):
            res = {}
        res["_rc"] = p.returncode
        res["_err"] = p.stderr.decode("utf-8", errors="replace").strip()
        return res


def check_package(pkg: Path) -> list:
    """Re-derive what a problem package claims about itself: the hash gate passes, and each tier's baseline answer
    re-scores to contract.baseline.per_tier within the contract's noise.  -> problems (Chinese), empty = sound."""
    pkg = Path(pkg)
    try:
        contract = _load(pkg / "contract.json")
        base, noise = contract["baseline"], float(contract["objective"]["noise"])
        per_tier = base["per_tier"]
    except (OSError, ValueError, KeyError, TypeError) as e:
        return [f"contract.json 读不出基线或噪声：{type(e).__name__}: {e}"]
    bad = []
    for tier, want in per_tier.items():
        sol = pkg / (base.get("solution") or {}).get(tier, f"eval/baseline_t{tier}")
        r = score(pkg, tier, sol)
        value = (r.get("primary") or {}).get("value")
        if r.get("hash_ok") is not True:
            bad.append(f"tier {tier}：哈希闸未通过（{json.dumps(r.get('hash_mismatch'), ensure_ascii=False)} {r['_err'][-300:]}）")
        elif r.get("isolation") != "I":
            bad.append(f"tier {tier}：评测器没有在 -I 隔离下运行")
        elif not isinstance(value, (int, float)) or abs(value - want) > noise:
            bad.append(f"tier {tier}：基线复评 {value!r}，合同写的是 {want!r}（噪声 {noise:g}）")
    return bad


# ------------------------------------------------------------------------------------------------- toy project

def _toml_value(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(_toml_value(x) for x in v) + "]"
    if isinstance(v, dict):
        return "{ " + ", ".join(f"{_toml_key(k)} = {_toml_value(x)}" for k, x in v.items()) + " }"
    return json.dumps("" if v is None else str(v), ensure_ascii=False)


def _toml_key(k) -> str:
    return k if re.fullmatch(r"[A-Za-z0-9_-]+", str(k)) else json.dumps(str(k), ensure_ascii=False)


def _toml_table(path: str, d: dict, out: list) -> None:
    out.append(f"\n[{path}]")
    out += [f"{_toml_key(k)} = {_toml_value(v)}" for k, v in d.items() if not isinstance(v, dict)]
    for k, v in d.items():
        if isinstance(v, dict):
            _toml_table(f"{path}.{_toml_key(k)}", v, out)


def make_project(root: Path, name: str, profile_name: str, profile: dict, cards: dict, extra: dict | None = None) -> Path:
    """A project (SPEC section 3) holding the toy domain, card and problem package, with EVERY role given to one
    agent profile.  Written here rather than through `arkit init` so that the acceptance test does not depend on it."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    if any(root.iterdir()):
        raise Fail("project", f"目录不是空的：{root}")
    for sub in ("domain", "cards", "problems", "sources"):
        shutil.copytree(TOY / sub, root / sub, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    (root / "plans").mkdir()
    (root / "notes").mkdir()
    (root / "notes" / "brief.md").write_text(
        "# brief\n\n玩具示例项目（arkit 自带）：在单位正方形里放 12 个点，使最近两点的距离最大。\n"
        "用途：验证安装（selftest）或验证智能体 CLI 能跑通（demo）。不是研究课题。\n", encoding="utf-8", newline="\n")
    roles = {"default": profile_name}
    for cap, card in sorted(cards.items()):
        for r in card.get("roles") or ():
            roles[f"{cap}.{r['role']}"] = profile_name
    cfg = {"project": {"name": name, "language": "zh"}, "agents": {profile_name: profile}, "roles": roles,
           "access": {"max": "full"}, "compute": {"backend": "local", "workers": 2}, "budget": {"tokens_max": 0}}
    cfg.update(extra or {})
    lines = ["# written by arkit.examples.cli; a throw-away project"]
    for k, v in cfg.items():
        _toml_table(k, v, lines)
    text = "\n".join(lines) + "\n"
    tomllib.loads(text)                                        # never leave a config behind that cannot be read
    (root / "arkit.toml").write_text(text, encoding="utf-8", newline="\n")
    return root


def _fill(template: str, ids: dict) -> str:
    return re.sub(r"\{(\w+)\}", lambda m: str(ids.get(m[1], "*")), template)


def build_plan(plan_id: str, caps, cards: dict, sources: dict, ids: dict, params: dict, goal: str,
               tokens_max: int = 0, auto_budget: bool = True):
    """Wire `caps` into a plan (SPEC section 9) by artifact kind: an input comes from the nearest earlier step that
    outputs its kind, else from the project (`sources`: kind -> relative path).
    Every capability gate is answered automatically ("*": gate keys are numbered at run time, e.g. outline.2).
    The budget gate is a different thing, the spending limit, and the engine answers it by itself only when it
    is named: `auto_budget` (the token-free selftest) names it, a run on a real agent must stop there.
    -> (plan, outs) with outs = [(step id, cap, kind, relative output path)]."""
    steps, outs, made, gates = [], [], {}, []
    for i, cap in enumerate(caps, 1):
        card, sid = cards[cap], f"s{i}"
        inputs = {}
        for inp in card.get("inputs") or ():
            kind = inp.get("kind", "")
            # a domain that was not built is still offered where a built one is asked; the plan check then says so
            src = sources.get(kind) or (sources.get("domain") if kind == "domain_built" else None)
            if kind in made:
                inputs[inp["name"]] = {"from": made[kind]}
            elif src:
                inputs[inp["name"]] = {"path": src}
            elif inp.get("required", True):
                raise Fail(f"plan {plan_id}", f"能力 {cap} 的必需输入 {inp['name']}（kind: {kind}）在玩具项目里没有来源")
        declared = {p.get("name") for p in card.get("params") or ()}
        step = {"id": sid, "cap": cap, "inputs": inputs}
        chosen = {k: v for k, v in (params.get(cap) or {}).items() if k in declared}
        if chosen:
            step["params"] = chosen
        steps.append(step)
        # the engine fills an output path from the step's params (card defaults included) before the ids of inputs
        own = {p["name"]: p["default"] for p in card.get("params") or () if isinstance(p.get("default"), str)
               and p["default"]}
        for o in card.get("outputs") or ():
            made[o["kind"]] = f"{sid}.{o['name']}"
            outs.append((sid, cap, o["kind"],
                         _fill(o.get("path") or KIND_PATH.get(o["kind"], ""), {**ids, **own, **chosen})))
        for g in card.get("gates") or ():
            # SPEC does not fix how auto_gates names a gate; all three spellings are listed (see docs/examples.md)
            gates += [g["id"], f"{sid}.{g['id']}", f"{cap}.{g['id']}"]
    plan = {"plan_id": plan_id, "goal_zh": goal, "steps": steps, "budget": {"tokens_max": int(tokens_max)},
            "auto_gates": list(dict.fromkeys([*gates, *(["budget"] if auto_budget else []), "*"]))}
    return plan, outs


class _Session:
    """One temporary project being driven: commands with a shared deadline, plans, output checks."""

    def __init__(self, kit: Kit, root: Path, timeout_s: float, say, tag: str):
        self.kit, self.root, self.tag = kit, Path(root), tag
        self._say, self._deadline, self._ref = say, time.monotonic() + timeout_s, {}
        self.sources = {k: v for k, v in ((k, _fill(t, TOY_IDS)) for k, t in KIND_PATH.items())
                        if k not in ("domain_built",) and (self.root / v).exists()}

    def say(self, label: str, msg: str) -> None:
        self._say(f"{self.tag}: {label:<9} {msg}")

    def left(self) -> float:
        return self._deadline - time.monotonic()

    def cli(self, *args, where: str = "") -> tuple:
        where = where or " ".join(args[:2])
        if self.left() <= 0:
            raise Fail(where, "时间用完，没有再启动这条命令")
        proc = self.kit.spawn(self.root, args)
        rc = proc.wait(self.left())
        if rc is None:
            raise Fail(where, "超时，已杀掉进程树。最后的输出：\n" + _tail(proc.output()))
        return rc, proc.output()

    def submit(self, plan: dict, quote: str) -> None:
        """Write the plan, check it and approve it.  SPEC writes `arkit plan check <plan>` without saying whether
        <plan> is the file or the id, so the file is tried first; check.json tells whether the plan was understood."""
        pid = plan["plan_id"]
        _dump(self.root / "plans" / f"{pid}.json", plan)
        marker = self.root / ".arkit" / "plans" / pid / "check.json"
        rc, text, ref = 1, "", pid
        for ref in (f"plans/{pid}.json", pid):
            rc, text = self.cli("plan", "check", ref)
            if rc == 0 or marker.exists():
                break
        if rc != 0:
            raise Fail(f"plan check {pid}", _tail(text, 40))
        self._ref[pid] = ref
        # these two commands answer their gates themselves, and say so: that is what the flag records
        rc, text = self.cli("plan", "approve", ref, "--quote", quote, "--allow-auto-gates")
        if rc != 0:
            raise Fail(f"plan approve {pid}", _tail(text))

    def run(self, pid: str, interrupt_at: str | None = None) -> float:
        """Run the plan in the foreground until it ends.  With interrupt_at, first start it, kill the whole process
        tree as soon as that step's run directory appears, and then resume: the plan must still finish."""
        args, t0 = ("run", self._ref[pid], "--foreground"), time.monotonic()
        if interrupt_at:
            mark = self.root / ".arkit" / "plans" / pid / "steps" / interrupt_at
            proc = self.kit.spawn(self.root, args)
            while proc.poll() is None and not mark.exists() and self.left() > 0:
                time.sleep(0.02)
            if proc.poll() is None:
                proc.kill()
                if not mark.exists():
                    raise Fail(f"run {pid}", f"超时：步骤 {interrupt_at} 一直没有开始。\n" + _tail(proc.output()))
                self.say("interrupt", f"在步骤 {interrupt_at} 运行中杀掉了进程树，下面续跑")
            else:
                self.say("interrupt", f"运行在打断之前就结束了（退出码 {proc.poll()}），下面的续跑只验证重入")
        rc, text = self.cli(*args, where=f"run {pid}")
        if rc != 0:
            raise Fail(f"run {pid}", _tail(text, 40) + self._pending())
        return time.monotonic() - t0

    def _pending(self) -> str:
        out = []
        for f in sorted((self.root / ".arkit" / "gates").glob("*.json")):
            try:
                g = _load(f)
            except (OSError, ValueError):
                continue
            if g.get("status") == "pending":
                out.append(f"\n未自动通过的闸门 {f.stem}：{g.get('title', '')} {g.get('options', '')}")
        return "".join(out)

    def verify(self, outs) -> None:
        for sid, cap, kind, rel in outs:
            paths = sorted(self.root.glob(rel)) if "*" in rel else [self.root / rel]
            paths = [p for p in paths if p.exists()]
            if not paths:
                raise Fail(f"{cap} output", f"步骤 {sid}（{cap}）没有写出 {kind}：{rel}" + self._pending())
            for p in paths:
                shown = p.relative_to(self.root).as_posix()
                try:
                    problems = self.kit.check(kind, p)
                except Exception as e:  # noqa: BLE001  a broken checker is a failed install, not a crash
                    raise Fail(f"check {kind}", f"{type(e).__name__}: {e}") from None
                if problems:
                    raise Fail(f"check {kind} {shown}", "\n".join(str(x) for x in problems))
                self.say(f"{sid} {cap}", f"-> {shown} [{kind}] ok")
                self.sources[kind] = shown

    def usage(self) -> dict:
        """Totals of .arkit/usage.jsonl.  A line holds the four counters either at top level or under "usage"."""
        tot = {"calls": 0, "input": 0, "cache_create": 0, "cache_read": 0, "output": 0}
        try:
            lines = (self.root / ".arkit" / "usage.jsonl").read_text(encoding="utf-8").splitlines()
        except OSError:
            lines = []
        for line in lines:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            u = d.get("usage") if isinstance(d.get("usage"), dict) else d
            tot["calls"] += 1
            for k in ("input", "cache_create", "cache_read", "output"):
                if isinstance(u.get(k), (int, float)):
                    tot[k] += u[k]
        tot["effective"] = tot["input"] + tot["cache_create"] + 0.1 * tot["cache_read"] + tot["output"]
        return tot


def _rmtree(root: Path) -> None:
    """Remove the temporary project.  A race leaves a read-only copy of the package (runs/<pid>/_pkg), which a
    plain rmtree cannot delete on Windows; without this every passing selftest would litter the temp directory."""
    def retry(fn, path, _exc):
        try:
            os.chmod(path, stat.S_IWRITE | stat.S_IREAD | stat.S_IEXEC)
            os.chmod(os.path.dirname(path), stat.S_IWRITE | stat.S_IREAD | stat.S_IEXEC)
            fn(path)
        except OSError:
            pass
    try:
        shutil.rmtree(root, onexc=retry) if sys.version_info >= (3, 12) else shutil.rmtree(root, onerror=retry)
    except OSError:
        pass


def _finish(tag: str, say, root: Path | None, keep: bool, fail: Fail | None) -> int:
    if fail and fail.detail:
        say("\n".join("    " + line for line in fail.detail.splitlines()))
    if root is not None:
        if keep or fail:
            say(f"{tag}: 项目目录保留在 {root}")
        else:
            _rmtree(root)
    say(f"{tag}: FAILED {fail.where}" if fail else f"{tag}: ok")
    return 1 if fail else 0


def _printer():
    for s in (sys.stdout, sys.stderr):                 # a legacy console code page must not turn a report into a crash
        try:
            s.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    return lambda msg: print(msg, flush=True)


# ---------------------------------------------------------------------------------------------------- selftest

def selftest(keep: bool = False, interrupt: bool = False, timeout_s: float = 120.0, kit: Kit | None = None,
             say=None) -> int:
    """Offline end-to-end check of the install.  -> 0 when sound.  One line per step, then `selftest: ok` or
    `selftest: FAILED <where>`; on failure the temporary project is kept for inspection."""
    kit, say, root, fail = kit or Kit(), say or _printer(), None, None
    # the acceptance test must give the same verdict with and without a LaTeX install (doctor reports LaTeX itself)
    kit.extra_env = {"ARKIT_LATEX_ENGINE": os.environ.get("ARKIT_LATEX_ENGINE") or "none"}
    try:
        root = Path(tempfile.mkdtemp(prefix="arkit_selftest_")).resolve()
        cards = kit.cards()
        mock = {"cli": "mock", "max_parallel": 4, "tiers": {t: builtin_cheap("mock") for t in TIERS}}
        make_project(root, "selftest", "mock", mock, cards)
        s = _Session(kit, root, timeout_s, say, "selftest")
        s.say("project", str(root))
        bad = check_package(root / "problems" / "toy")
        if bad:
            raise Fail("toy evaluator", "\n".join(bad))
        s.say("evaluator", "玩具题：哈希闸通过，各 tier 基线复评与合同一致")
        s.verify([("toy", "input", k, s.sources[k]) for k in ("card", "domain", "problem")])
        missing = [c for c in CHAIN if c not in cards]
        if missing:
            raise Fail("caps", "没有安装这些能力（arkit/caps/<id>/card.json 不存在）：" + ", ".join(missing))
        ids = {**TOY_IDS, "pid": SELFTEST_PARAMS["build"]["pid"], "name": SELFTEST_PARAMS["write"]["name"]}
        plan, outs = build_plan("selftest", CHAIN, cards, s.sources, ids, SELFTEST_PARAMS,
                                "离线自检：用模拟智能体把玩具题从定题走到成文")
        s.submit(plan, "selftest: offline run with the mock CLI, started by `arkit selftest`")
        s.say("plan", " -> ".join(CHAIN) + "：已检查并批准")
        secs = s.run("selftest", interrupt_at=plan["steps"][1]["id"] if interrupt else None)
        s.say("run", f"build -> solve -> finalize -> write 跑完，{secs:.1f} s")
        s.verify(outs)
        if kit.extra_env["ARKIT_LATEX_ENGINE"] == "none":
            s.say("latex", "自检不编译 PDF（论文交付的是 .tex 源文件）；要验证 LaTeX：arkit latex selftest")
        rest = [c for c in EXTRAS_FIRST if c in cards] + sorted(set(cards) - set(CHAIN) - set(EXTRAS_FIRST))
        for cap in rest:
            try:
                plan, outs = build_plan(f"st_{cap}", [cap], cards, s.sources, ids, SELFTEST_PARAMS, f"离线自检：{cap}")
            except Fail as e:
                s.say("skip", f"{cap}：{e.detail}")
                continue
            s.submit(plan, f"selftest: offline run of {cap} with the mock CLI")
            secs = s.run(plan["plan_id"])
            s.say("run", f"{cap} 跑完，{secs:.1f} s")
            s.verify(outs)
    except Fail as e:
        fail = e
    except Exception as e:  # noqa: BLE001  the acceptance command must end with its verdict line, never a traceback
        fail = Fail(f"{type(e).__name__}", str(e))
    return _finish("selftest", say, root, keep, fail)


# -------------------------------------------------------------------------------------------------------- demo

def find_profile(agent: str | None, start: Path) -> tuple:
    """-> (profile name, profile with every tier set to its cheap tier, where it came from).
    Looked up in the arkit.toml of the project around `start`; `agent` may also name a CLI directly."""
    cfg, origin = {}, ""
    for d in (start, *start.parents):
        if (d / "arkit.toml").is_file():
            try:
                cfg, origin = tomllib.loads((d / "arkit.toml").read_text(encoding="utf-8")), str(d / "arkit.toml")
            except (OSError, ValueError) as e:
                raise Fail("profile", f"{d / 'arkit.toml'} 读不了：{e}") from None
            break
    agents = cfg.get("agents") or {}
    name = agent or (cfg.get("roles") or {}).get("default")
    if name in agents:
        prof = dict(agents[name])
    else:
        if name is None:
            name = next((c for c in ("claude", "codex", "agy") if shutil.which(c)), None)
        if name not in KNOWN_CLIS:
            known = ", ".join(sorted(agents)) or "（当前目录不在任何 arkit 项目里）"
            raise Fail("profile", f"找不到智能体配置 {name!r}。可用的配置：{known}；"
                                  "也可以直接写 --agent claude|codex|agy，用项目模板里该 CLI 的 cheap 档。")
        prof, origin = {"cli": name, "tiers": {"cheap": builtin_cheap(name)}}, "内置缺省（项目模板的 cheap 档）"
    tiers = prof.get("tiers") or {}
    cheap = tiers.get("cheap") or tiers.get("standard") or next(iter(tiers.values()), None) or {"model": "", "effort": "low"}
    # role cards ask for strong or standard tiers; the demo must stay cheap whatever they ask
    prof["tiers"] = {t: dict(cheap) for t in TIERS}
    return name, prof, origin


DEMO_TOKENS_MAX = {False: 3_000_000, True: 20_000_000}   # default cap of the demo plan: solve only / --full


def demo(agent: str | None = None, full: bool = False, directory: str | None = None, routes: int = 1,
         rounds: int = 2, timeout_min: float | None = None, tokens_max: int | None = None, kit: Kit | None = None,
         say=None, start: Path | None = None) -> int:
    """A real, tiny run on the toy problem: solve with `routes` route(s) and `rounds` rounds on the cheap tier
    (`full` adds finalize and write with one content and one polish round).  Prints measured tokens and time.
    The project directory is always kept: it holds the results."""
    kit, say, root, fail = kit or Kit(), say or _printer(), None, None
    caps = ("solve", "finalize", "write") if full else ("solve",)
    tokens_max = DEMO_TOKENS_MAX[bool(full)] if tokens_max is None else int(tokens_max)
    timeout_s = 60.0 * (timeout_min or (240 if full else 60))
    try:
        name, profile, origin = find_profile(agent, Path(start or Path.cwd()).resolve())
        cards = kit.cards()
        missing = [c for c in caps if c not in cards]
        if missing:
            raise Fail("caps", "没有安装这些能力：" + ", ".join(missing))
        root = Path(directory).resolve() if directory else Path(tempfile.mkdtemp(prefix="arkit_demo_")).resolve()
        make_project(root, "demo", name, profile, cards)
        s = _Session(kit, root, timeout_s, say, "demo")
        pkg = root / "problems" / "toy"
        r = _load(pkg / "routes.json")
        r["routes"] = r["routes"][:max(1, routes)]
        _dump(pkg / "routes.json", r)
        c = _load(pkg / "contract.json")
        c["budget"].update(rounds_max=rounds, new_route_bonus_rounds=0, max_parallel=len(r["routes"]))
        _dump(pkg / "contract.json", c)
        s.say("project", str(root))
        s.say("agent", f"{name}（cli = {profile.get('cli')}，全部角色用 cheap 档 {json.dumps(profile['tiers']['cheap'])}；来自 {origin}）")
        s.say("scope", f"{' -> '.join(caps)}；{len(r['routes'])} 条路线 × 最多 {rounds} 轮；"
                       "智能体会在上面的项目目录里无人值守地执行命令" + ("" if profile.get("cli") != "mock" else "（mock：不产生真实调用）"))
        params = {"solve": {"rounds_max": rounds, "routes_max": len(r["routes"])},
                  "write": {"journal": JOURNAL, "name": "toy", "content": 1, "polish": 1}}
        if full:
            lacking = {"content", "polish"} - {p.get("name") for p in cards["write"].get("params") or ()}
            if lacking:
                s.say("note", f"write 的能力卡没有参数 {sorted(lacking)}，成文按它的默认轮数运行")
        plan, outs = build_plan("demo", caps, cards, s.sources, TOY_IDS, params,
                                "演示：用真实智能体的便宜档在玩具题上跑通", tokens_max, auto_budget=False)
        s.say("budget", f"token 上限 {tokens_max:,}：用到上限时运行会停在预算关口，不会自动继续" if tokens_max
              else "没有设 token 上限（--tokens-max 0）")
        s.submit(plan, f"demo: the user ran `arkit demo` (agent {name}, {'full' if full else 'solve only'})")
        s.say("plan", "已检查并批准，开始运行（要中途看进度：另开终端，在项目目录里运行 arkit status）")
        try:
            secs = s.run("demo")
        except KeyboardInterrupt:
            raise Fail("interrupted", f"已中断。续跑：cd {root} && arkit run {s._ref['demo']}") from None
        s.verify(outs)
        for f in sorted((root / "runs" / "toy" / "scores").glob("score_t*_*.json")):
            try:
                value = (_load(f).get("primary") or {}).get("value")
            except (OSError, ValueError):
                continue
            s.say("score", f"{f.stem} = {value!r}（编排器复评；基线 tier 0 = {c['baseline']['per_tier']['0']:.4f}，越大越好）")
        u = s.usage()
        s.say("tokens", f"{u['calls']} 次调用：input {u['input']:,}  cache_create {u['cache_create']:,}  "
                        f"cache_read {u['cache_read']:,}  output {u['output']:,}  有效 {u['effective']:,.0f}"
                        "（= input + cache_create + 0.1 × cache_read + output）")
        s.say("time", f"{secs:.0f} s（{secs / 60:.1f} 分钟）")
    except Fail as e:
        fail = e
    except Exception as e:  # noqa: BLE001
        fail = Fail(f"{type(e).__name__}", str(e))
    return _finish("demo", say, root, True, fail)


# --------------------------------------------------------------------------------------------------------- cli

def register(subparsers) -> None:
    """Called by arkit.cli (SPEC section 10).  Each sub-parser sets `func(args) -> int`."""
    p = subparsers.add_parser("selftest", help="离线自检：玩具题 + 模拟智能体跑通 build → solve → finalize → write",
                              description="离线自检（offline self-test）。不需要联网、登录或 LaTeX，两分钟内结束；"
                                          "最后一行是 selftest: ok 或 selftest: FAILED <哪一步>，退出码 0 表示安装完好。")
    p.add_argument("--keep", action="store_true", help="保留临时项目目录以便查看（失败时总是保留）")
    p.add_argument("--interrupt", action="store_true", help="额外验证断点续跑：在第二步运行中杀掉进程，再续跑到结束")
    p.add_argument("--timeout", type=float, default=120.0, metavar="SECONDS", help="总时限，默认 120 秒")
    p.set_defaults(func=lambda a: selftest(keep=a.keep, interrupt=a.interrupt, timeout_s=a.timeout))

    p = subparsers.add_parser("demo", help="真实小跑：用便宜档智能体在玩具题上跑通，打印实测 token 和用时",
                              description="真实演示（会消耗少量额度）：默认只做 solve，1 条路线、2 轮，全部角色用 cheap 档。")
    p.add_argument("--agent", metavar="PROFILE", help="arkit.toml 里的智能体配置名，或直接写 claude / codex / agy；"
                                                      "缺省用当前项目的 [roles] default")
    p.add_argument("--full", action="store_true", help="再加 finalize 和 write（成文的内容轮、润色轮各 1 轮）")
    p.add_argument("--dir", metavar="DIR", help="演示项目放在哪个空目录；缺省是系统临时目录（不会自动删除）")
    p.add_argument("--routes", type=int, default=1, help="路线条数，1 或 2，默认 1")
    p.add_argument("--rounds", type=int, default=2, help="每条路线最多几轮，默认 2")
    p.add_argument("--timeout-min", type=float, default=None, help="总时限（分钟）；默认 60，--full 时 240")
    p.add_argument("--tokens-max", type=int, default=None,
                   help="计划的 token 上限（到上限时停在预算关口）；默认 300 万，--full 时 2000 万；0 表示不设")
    p.set_defaults(func=lambda a: demo(agent=a.agent, full=a.full, directory=a.dir, routes=a.routes, rounds=a.rounds,
                                       timeout_min=a.timeout_min, tokens_max=a.tokens_max))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m arkit.examples.cli", description=__doc__.split("\n\n")[0])
    register(ap.add_subparsers(dest="cmd", required=True))
    a = ap.parse_args(argv)
    return int(a.func(a) or 0)


if __name__ == "__main__":
    sys.exit(main())
