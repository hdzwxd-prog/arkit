"""Run: what a capability's `run(run)` receives. Memoized steps, agent calls, gates, tool calls, notes, usage.

State of one run is <run.dir>/state.json:
  {"cap", "plan", "step", "keys": {key: {"st": "done", "kind", "result", "t", "seconds"}}, "notes": {...},
   "usage": {...totals...}, "agent_calls": {key: n}, "last_log": "...", "t": "..."}
Everything a capability needs to continue after Paused or a crash is in that file and in the files it wrote.
"""
from __future__ import annotations

import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Sequence

from .. import schema as jschema
from .. import util
from ..config import Project, as_project, min_access
from . import gates, ledger, stage
from .errors import Paused, StepFailed

REPLY_DIR = ".arkit/replies"   # inside the agent's working directory, so a workspace-only sandbox can write it

REPLY_FILE = """

When you are done, write your reply as one JSON object to the file {path} (UTF-8) with exactly these fields:
{fields}
Write nothing else into that file. Your final message can be one short line."""

REPLY_TEXT = """

When you are done, end your final message with your reply as one JSON object with exactly these fields:
{fields}"""

_sem_lock = threading.Lock()
_sems: dict[tuple, threading.Semaphore] = {}
# Budget: calls that were started and are not in the ledger yet, as {(project root, plan): [role, ...]}. Steps of
# one plan run in threads of one process and share the plan's budget, so this is per process, not per Run.
_budget_lock = threading.Lock()
_inflight: dict[tuple, list] = {}


def _semaphore(project: Project, profile: dict) -> threading.Semaphore:
    """One semaphore per agent profile: at most max_parallel calls of it at once in this process."""
    k = (str(project.root), profile["name"])
    with _sem_lock:
        if k not in _sems:
            _sems[k] = threading.Semaphore(max(1, int(profile.get("max_parallel") or 1)))
        return _sems[k]


def reply_protocol(schema: dict, reply_path: Path | None) -> str:
    fields = jschema.describe(schema) or "(see the JSON Schema below)"
    nested = any(isinstance(v, dict) and ("properties" in v or "items" in v)
                 for v in (schema.get("properties") or {}).values())
    if nested or not schema.get("properties"):
        fields += "\nJSON Schema of the reply: " + json.dumps(schema, ensure_ascii=False)
    if reply_path is None:
        return REPLY_TEXT.format(fields=fields)
    return REPLY_FILE.format(path=reply_path.as_posix(), fields=fields)


def missing_need(workdir: Path, need: Sequence[str]) -> list[str]:
    """A result event is not proof of completion: every needed file must exist, be non-empty, and parse if JSON."""
    out = []
    for n in need:
        p = Path(n) if Path(n).is_absolute() else workdir / n
        if p.is_dir():
            if not any(p.iterdir()):
                out.append(f"required directory is empty: {n}")
        elif not p.is_file():
            out.append(f"required file is missing: {n}")
        elif p.stat().st_size == 0:
            out.append(f"required file is empty: {n}")
        elif p.suffix.lower() == ".json":
            try:
                json.loads(p.read_bytes().decode("utf-8-sig"))
            except ValueError as e:
                out.append(f"required file is not valid JSON: {n} ({e})")
    return out


class Run:
    def __init__(self, project, cap: str, dir, inputs: dict | None = None, params: dict | None = None,
                 outputs: dict | None = None, *, plan: str = "adhoc", step: str | None = None,
                 card: dict | None = None, auto_gates: Sequence[str] = (), budget: dict | None = None,
                 policy: stage.Policy | None = None):
        self.project: Project = as_project(project)
        self.cap = cap
        self.dir = Path(dir)
        self.inputs: dict[str, Path] = {k: Path(v) for k, v in (inputs or {}).items()}
        self.params: dict = dict(params or {})
        self.outputs: dict[str, Path] = {k: Path(v) for k, v in (outputs or {}).items()}
        self.plan = plan
        self.step_id = step or cap
        if card is None:
            from .. import caps
            card = caps.discover().get(cap) or {}
        self.card = card
        self.auto_gates = tuple(auto_gates or ())
        self.budget = dict(budget or {})
        self.policy = policy
        self._lock = threading.RLock()
        self._klocks: dict[str, threading.Lock] = {}
        self.dir.mkdir(parents=True, exist_ok=True)
        self._file = self.dir / "state.json"
        try:
            st = util.jload(self._file, None, backup=True, strict=True)
        except ValueError as e:
            raise StepFailed(
                f"运行状态文件损坏且没有可用备份，为避免悄悄从头重跑已停止: {e}。"
                f"处理办法：arkit reset {plan} {self.step_id} —— 把这一步的运行记录和已有产物移到 "
                f".arkit/plans/{plan}/archive/ 下，再用 arkit run {plan} 从头重跑这一步"
                f"（依赖它的后续步骤也会重跑，这一步已经花掉的 token 要再花一次）。") from None
        self._state: dict = st if isinstance(st, dict) else {}
        self._state.update(cap=cap, plan=plan, step=self.step_id)
        for k, v in (("keys", {}), ("notes", {}), ("usage", ledger.empty()), ("agent_calls", {}), ("last_log", "")):
            self._state.setdefault(k, v)

    # ------------------------------------------------------------ state

    def _save(self) -> None:
        with self._lock:
            self._state["t"] = util.now()
            util.jsave(self._file, self._state, backup=True)

    def done(self, key: str) -> bool:
        """True when `key` already has a stored result."""
        with self._lock:
            return (self._state["keys"].get(key) or {}).get("st") == "done"

    def _stored(self, key: str):
        rec = self._state["keys"].get(key)
        if rec and rec.get("st") == "done":
            return True, json.loads(json.dumps(rec.get("result")))
        return False, None

    def _memo(self, key: str, fn: Callable[[], Any], kind: str) -> Any:
        key = str(key)
        with self._lock:
            hit, val = self._stored(key)
            if hit:
                return val
            klock = self._klocks.setdefault(key, threading.Lock())
        with klock:  # the same key asked twice at once runs once
            with self._lock:
                hit, val = self._stored(key)
            if hit:
                return val
            t0 = time.time()
            result = fn()
            try:
                # through JSON once, so the first run returns exactly what a resumed run will return; a lone
                # surrogate (a broken "\\ud83d" escape in an agent's reply) could not be written to state.json
                result = util.scrub(json.loads(json.dumps(result, ensure_ascii=False)))
            except (TypeError, ValueError) as e:
                raise StepFailed(f"步骤 {key} 的结果不能存成 JSON: {e}") from None
            with self._lock:
                self._state["keys"][key] = {"st": "done", "kind": kind, "result": result, "t": util.now(),
                                            "seconds": round(time.time() - t0, 1)}
                self._save()
            return result

    def step(self, key: str, fn: Callable[[], Any]) -> Any:
        return self._memo(key, fn, "step")

    # ------------------------------------------------------------ log, notes, usage

    def log(self, msg: str) -> None:
        line = util.log(f"[{self.plan}/{self.step_id}] {msg}")
        with self._lock:
            try:
                with open(self.dir / "run.log", "a", encoding="utf-8", errors="replace", newline="\n") as h:
                    h.write(line + "\n")
            except OSError:
                pass
            self._state["last_log"] = line
            self._save()

    def note(self, **kv) -> None:
        with self._lock:
            self._state["notes"].update(json.loads(json.dumps(kv, ensure_ascii=False, default=str)))
            self._save()

    def usage(self) -> dict:
        with self._lock:
            return dict(self._state["usage"])

    # ------------------------------------------------------------ gates and budget

    def _auto(self, key: str) -> bool:
        a = self.auto_gates
        return any(x in a for x in ("*", key, f"{self.step_id}.{key}", f"{self.cap}.{key}",
                                    gates.gate_id(self.plan, self.step_id, key)))

    def gate(self, key: str, *, title: str, question: str, options: Sequence[str], files: Sequence[str] = (),
             detail: str = "") -> str:
        gid = gates.gate_id(self.plan, self.step_id, key)
        auto = self._auto(key)
        unasked = auto and (gates.get(self.project, gid) or {}).get("status") != "decided"
        try:
            choice = gates.ask(self.project, gid, plan=self.plan, step=self.step_id, key=key, title=title,
                               question=question, options=options, files=files, detail=detail, auto=auto)
        except Paused:
            self.note(waiting=f"gate {gid}")
            raise
        if unasked:  # a decision nobody made must at least be visible in the log and in `arkit status`
            self.log(f"关口 {gid}（{title}）按计划的 auto_gates 自动选了 {choice!r}，没有问用户")
        return choice

    def _budget_cap(self) -> int:
        caps_ = [int(x) for x in ((self.budget or {}).get("tokens_max"),
                                  (self.project.config.get("budget") or {}).get("tokens_max")) if x]
        return min(caps_) if caps_ else 0

    def _budget_key(self) -> tuple:
        return (str(self.project.root), self.plan)

    def _budget_used(self) -> tuple[int, int, int]:
        """(booked effective tokens of the plan, estimate for its calls that are running now, how many run).
        A running call is counted at the mean of the booked calls of its role (of all roles when that role has
        none yet; nothing when the plan has no booked call at all)."""
        rows = ledger.rows(self.project, self.plan)
        cost: dict[str, list[float]] = {}
        for r in rows:
            cost.setdefault(r.get("role") or "", []).append(util.eff_tokens(r))
        every = [x for v in cost.values() for x in v]
        live = list(_inflight.get(self._budget_key(), ()))
        est = sum(sum(c) / len(c) for c in ((cost.get(role) or every) for role in live) if c)
        return int(round(sum(every))), int(round(est)), len(live)

    def _budget_auto(self) -> bool:
        # only by name: "*" covers the gates of capabilities, never the user's spending limit
        return "budget" in self.auto_gates

    def check_budget(self, reserve: str | None = None) -> bool:
        """Budget gate of the plan: checked before each agent call and before each step starts.

        It is a cap between calls: a call that is already running is never cut off, so one long call can
        overshoot it. Calls started together (run.parallel, parallel steps) are counted while they run, at the
        mean cost of the calls booked so far, so a batch cannot pass the check as one. Each "continue" allows one
        more full budget. `reserve` (a role) counts the call that is about to start; the caller must pair a True
        return with release_budget()."""
        cap = self._budget_cap()
        if cap <= 0:
            return False
        with _budget_lock:
            booked, est, live = self._budget_used()
            used = booked + est
            n = int(used // cap)
            if n >= 1:
                key = f"budget.{n}"
                running = f"（其中约 {est:,} 是正在进行的 {live} 次调用的估计）" if est else ""
                choice = gates.ask(
                    self.project, gates.gate_id(self.plan, "_plan", key), plan=self.plan, step="_plan", key=key,
                    title="token 预算已用完", options=["continue", "stop"],
                    question=f"计划 {self.plan} 已用有效 token {used:,}{running}，达到预算 {cap:,} 的 {n} 倍。"
                             f"continue = 再给一份预算继续；stop = 停在这里。",
                    detail="有效 token = input + cache_create + 0.1 × cache_read + output；arkit usage 可看明细。"
                           "预算在两次调用之间检查：已经开始的调用不会被打断，所以实际用量可能超出上限。",
                    auto=self._budget_auto())
                if choice == "stop":
                    raise StepFailed(f"token 预算已用完（{used:,} / {cap:,}），用户选择停止", status="budget")
            if reserve is not None:
                _inflight.setdefault(self._budget_key(), []).append(reserve)
            return reserve is not None

    def release_budget(self, role: str) -> None:
        with _budget_lock:
            live = _inflight.get(self._budget_key()) or []
            if role in live:
                live.remove(role)

    def budget_over(self) -> dict | None:
        """{"used", "cap"} when the plan is over its budget and nobody has been asked about it yet (the calls of
        a parallel batch finished above the cap, or the last call of a step crossed it); else None."""
        cap = self._budget_cap()
        if cap <= 0 or self._budget_auto():
            return None
        with _budget_lock:
            used = self._budget_used()[0]
        n = int(used // cap)
        g = gates.get(self.project, gates.gate_id(self.plan, "_plan", f"budget.{n}")) if n >= 1 else None
        if n < 1 or (g or {}).get("status") == "decided":
            return None
        return {"used": used, "cap": cap}

    # ------------------------------------------------------------ agent

    def agent(self, key: str, role: str, task: str, *, workdir: Path, schema: dict | None = None,
              need: Sequence[str] = (), tier: str | None = None, access: str | None = None, tries: int = 2,
              timeout_s: int | None = None, images: Sequence[str] = (), session: str | None = None,
              profile: str | None = None) -> dict:
        return self._memo(key, lambda: self._agent(str(key), role, task, Path(workdir), schema, tuple(need), tier,
                                                    access, tries, timeout_s, tuple(images), session, profile),
                          "agent")

    def _agent(self, key, role, task, workdir, schema, need, tier, access, tries, timeout_s, images, session,
               profile_name) -> dict:
        entry = next((r for r in (self.card.get("roles") or []) if r.get("role") == role), {})
        try:
            prof = self.project.role_profile(self.cap, role, profile_name)
        except KeyError as e:
            raise StepFailed(str(e.args[0]) if e.args else str(e)) from None
        cli = prof["cli"]
        tier = tier or entry.get("tier") or "standard"
        access = min_access(access or entry.get("access") or "full",
                            (self.project.config.get("access") or {}).get("max"))
        timeout_s = int(timeout_s or entry.get("timeout_s") or 6 * 3600)
        workdir = workdir.resolve()
        workdir.mkdir(parents=True, exist_ok=True)
        task = util.scrub(task)  # it goes into call.json and the prompt file; see util.scrub
        if schema is not None:
            bad = jschema.check_schema(schema)
            if bad:
                raise StepFailed(f"{self.cap}.{role} {key}: 回复格式定义有误: {'; '.join(bad)}")
        # an agent that may not write files replies in its final message
        reply_path = None
        if schema is not None and access != "read":
            reply_path = workdir / REPLY_DIR / f"{util.safe_name(key)}.json"
        prompt = task + (reply_protocol(schema, reply_path) if schema is not None else "")
        log_dir = self.dir / "agents"
        log_dir.mkdir(parents=True, exist_ok=True)
        total = ledger.empty()
        sem = _semaphore(self.project, prof)
        label = f"{role} {key}"

        def call(p: str, sess: str | None) -> dict:
            reserved = self.check_budget(reserve=role)  # may raise Paused (budget gate) or StepFailed (stop)
            try:
                return booked_call(p, sess)
            finally:
                if reserved:
                    self.release_budget(role)

        def booked_call(p: str, sess: str | None) -> dict:
            with self._lock:
                n = self._state["agent_calls"][key] = int(self._state["agent_calls"].get(key) or 0) + 1
                self._save()
            name = f"{util.safe_name(key)}.t{n}"
            name = name if name[0].isalnum() else "k" + name  # the adapter wants a plain file-name stem
            if reply_path is not None:
                # a reply left by an earlier, broken turn must never be taken for this turn's answer
                reply_path.parent.mkdir(parents=True, exist_ok=True)
                reply_path.unlink(missing_ok=True)
            call_file = log_dir / f"{name}.call.json"
            util.jsave(call_file, {"cap": self.cap, "role": role, "key": key, "workdir": str(workdir), "task": task,
                                   "schema": schema, "reply_path": str(reply_path) if reply_path else None,
                                   "need": list(need), "plan": self.plan, "step": self.step_id})
            env = {"ARKIT_CAP": self.cap, "ARKIT_ROLE": role, "ARKIT_KEY": key,
                   "ARKIT_REPLY": str(reply_path) if reply_path else "", "ARKIT_CALL": str(call_file),
                   "ARKIT_PLAN": self.plan, "ARKIT_STEP": self.step_id}
            if cli == "mock":  # no process is started, so size limits of a real environment block do not apply
                env.update(ARKIT_TASK=task, ARKIT_SCHEMA=json.dumps(schema) if schema is not None else "")
            t0 = time.time()
            with sem:
                try:
                    r = stage.call_adapter(prof, workdir, p, name=name, tier=tier, access=access, session=sess,
                                           images=images, timeout_s=timeout_s, env=env, log_dir=log_dir)
                except (Paused, StepFailed):
                    raise
                except Exception as e:  # an adapter bug must not look like a model failure that is worth retrying
                    raise StepFailed(f"{label}: 智能体适配器出错（{type(e).__name__}: {e}）") from e
            if not isinstance(r, dict):
                raise StepFailed(f"{label}: 智能体适配器返回的不是结果字典")
            r.setdefault("seconds", round(time.time() - t0, 1))
            row = ledger.record(self.project, plan=self.plan, step=self.step_id, cap=self.cap, role=role, key=key,
                                result=r, cli=cli)
            with self._lock:
                ledger.add(total, row)
                ledger.add(self._state["usage"], row)
                self._save()
            return r

        def validate(r: dict):
            reply, problems = None, []
            if schema is not None:
                reply, why = self._read_reply(reply_path, r.get("text") or "")
                if reply is None:
                    problems.append(why)
                else:
                    problems += [f"reply field problem: {p}" for p in jschema.validate(reply, schema)]
            return reply, problems + missing_need(workdir, need)

        out = stage.run_stage(
            call, prompt, validate=validate, session=session, label=label, log=self.log,
            policy=self.policy or stage.Policy(tries=max(1, int(tries))),
            check_hold=lambda: gates.check_hold(self.project, cli),
            set_hold=lambda seconds, why: gates.set_hold(self.project, cli, seconds=seconds, why=why,
                                                         profile=prof["name"], plan=self.plan, step=self.step_id,
                                                         key=key))
        r = out["result"]
        res = dict(out["value"]) if schema is not None else {"text": util.scrub(r.get("text") or "")}
        res.update(_usage=total, _status=r.get("status"), _session=r.get("session"))
        return res

    @staticmethod
    def _read_reply(reply_path: Path | None, text: str) -> tuple[dict | None, str]:
        why = "your final message does not end with the reply as one JSON object"
        if reply_path is not None:
            why = f"the reply file {reply_path.as_posix()} is missing"
            if reply_path.is_file():
                try:
                    obj = json.loads(reply_path.read_bytes().decode("utf-8-sig"))
                    if isinstance(obj, dict):
                        return util.scrub(obj), ""
                    why = f"the reply file {reply_path.as_posix()} must hold one JSON object"
                except ValueError as e:
                    why = f"the reply file {reply_path.as_posix()} is not valid JSON ({e})"
        obj = util.last_json_object(text)
        return (obj, "") if obj is not None else (None, why)

    # ------------------------------------------------------------ parallel, tools

    def parallel(self, thunks: Sequence[Callable[[], Any]], *, max_workers: int | None = None) -> list:
        thunks = list(thunks)
        if not thunks:
            return []
        results: list = [None] * len(thunks)
        errors: list = [None] * len(thunks)

        def one(i: int) -> None:
            try:
                results[i] = thunks[i]()
            except BaseException as e:  # collected, so the others finish before anything is raised
                errors[i] = e

        with ThreadPoolExecutor(max_workers=max(1, min(max_workers or 16, len(thunks)))) as ex:
            list(ex.map(one, range(len(thunks))))
        errs = [e for e in errors if e is not None]
        if errs:
            for kind in (KeyboardInterrupt, Paused):  # a pending gate must surface even if a sibling also failed
                for e in errs:
                    if isinstance(e, kind):
                        raise e
            raise errs[0]
        return results

    def sh(self, key: str, argv: Sequence[str], *, cwd: Path, timeout_s: int = 3600, check: bool = True) -> dict:
        def go() -> dict:
            try:
                rc, out = util.run([str(a) for a in argv], cwd=cwd, timeout=timeout_s)
            except TimeoutError as e:
                raise StepFailed(f"命令 {key} 超过 {timeout_s} 秒被终止: {' '.join(map(str, argv))[:200]}\n"
                                 f"{str(e)[-1500:]}", status="timeout") from None
            except OSError as e:
                raise StepFailed(f"命令 {key} 无法启动: {argv[0]}（{e}）") from None
            out = out[-200_000:]
            if check and rc != 0:
                raise StepFailed(f"命令 {key} 失败（退出码 {rc}）: {' '.join(map(str, argv))[:200]}\n{out[-1500:]}")
            return {"rc": rc, "out": out}

        return self._memo(key, go, "sh")
