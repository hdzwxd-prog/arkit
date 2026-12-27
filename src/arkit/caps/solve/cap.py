"""solve: several research routes race on one problem package.

One thread per route; a round is one fresh agent session (run.agent) whose only contract is its deliverables
(STATE.md, journal.jsonl, claims.json, patches.json, best/). After every round the orchestrator checks the
deliverables and re-scores the route's best solution itself (judge.py); self-reported numbers are never used.

State lives in runs/<pid>/state.json (atomic writes), so run() can be called again after a pause or a crash:
finished rounds are never repeated, a round that was in flight is asked for again under the same agent key.

Human controls: runs/<pid>/control.json
  {"pause": bool, "pause_why": str, "max_parallel": n, "hold": {rid: true}, "hold_engine": {profile: true}}

Everything under runs/<pid>/ and problems/<pid>/ is writable by the route agents. What the orchestrator must be able
to rely on later is therefore kept in its own step directory (run.dir): solve_seal.json holds the contract as it was
at race start (all but the budget), every route entry, and the sha256 of each file written under scores/, with a
copy of those files beside it. The race runs on the sealed contract and routes, not on what the files say now.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import socket
import sys
import threading
import time
from pathlib import Path

from arkit import caps, compute, util
from arkit.artifacts import problem as P
from arkit.artifacts import race as seal_kind
from arkit.engine import Paused, StepFailed
from arkit.util import jsave

from . import deliver, judge, rules

HERE = Path(__file__).resolve().parent
RID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,30}$")
GUIDES = ("strong", "weak", "none")
TIERS = ("strong", "standard", "cheap")
LANG = {"zh": "中文", "en": "English"}
SLOT_DEFAULTS = {"domain_line": "", "packages": "", "metric_examples": "", "proof_examples": "方法的可行性、收敛性，或某个约束必然满足的充分条件"}
# statuses of a failed session that are not the route's doing and not final: the step fails at once and resumes
# from the same round once the cause is fixed (login, access level, spending cap, network)
FATAL = ("auth", "denied", "budget", "transient")
jload = judge.jload


# ---------------------------------------------------------------- precondition check
def check(project, inputs: dict, params: dict) -> list[str]:
    pkg = Path(inputs["problem"])
    c, r = jload(pkg / "contract.json"), jload(pkg / "routes.json")
    bad = []
    if not isinstance(c, dict):
        return [f"{pkg.name}/contract.json 不存在或不是 JSON 对象"]
    routes = r.get("routes") if isinstance(r, dict) else None
    if not isinstance(routes, list) or not routes:
        return [f"{pkg.name}/routes.json 里没有路线（应为 {{\"routes\": [...]}}）"]
    obj = c.get("objective") or {}
    if obj.get("better") not in ("lower", "higher"):
        bad.append("contract.objective.better 必须是 lower 或 higher")
    if not isinstance(obj.get("noise"), (int, float)):
        bad.append("contract.objective.noise 必须是数（评测噪声，小于它的改进不算进展）")
    for f in ("problem.md", "eval/score.py"):
        if not (pkg / f).is_file():
            bad.append(f"题目包缺 {f}")
    if (pkg / "eval" / "HASHES.json").exists():
        bad += [f"eval/HASHES.json 校验不过：{x}" for x in judge.check_hashes(pkg)[:5]]
    agents = (getattr(project, "config", None) or {}).get("agents") or {}
    seen = set()
    for x in routes:
        rid = str(x.get("rid", ""))
        if not RID_RE.match(rid) or rid in seen:
            bad.append(f"路线 id 不合法或重复：{rid!r}（字母数字、下划线、连字符，最长 31）")
        seen.add(rid)
        if x.get("guidance", "none") not in GUIDES:
            bad.append(f"路线 {rid} 的 guidance 只能是 strong / weak / none")
        if x.get("engine") and agents and x["engine"] not in agents:
            bad.append(f"路线 {rid} 的 engine={x['engine']!r} 不是 arkit.toml 里的智能体配置名（现有：{', '.join(agents)}）")
        if x.get("tier") and x["tier"] not in TIERS:
            bad.append(f"路线 {rid} 的 tier 只能是 strong / standard / cheap")
        if not str(x.get("card_zh") or x.get("card") or "").strip():
            bad.append(f"路线 {rid} 没有路线卡（card_zh）")
    try:
        judge.trusted_files(_root(project, pkg), pkg, c)
    except ValueError as e:
        bad.append(f"contract.pkg_include 越出项目目录：{e}")
    return bad


def _root(project, pkg: Path) -> Path:
    return Path(getattr(project, "root", None) or Path(pkg).resolve().parents[1])


# ---------------------------------------------------------------- the race
class Race:
    def __init__(self, run):
        self.run, self.p = run, dict(run.params or {})
        self.pkg = Path(run.inputs["problem"]).resolve()
        self.pid = self.pkg.name
        self.dir = Path(run.outputs["race"]).resolve()
        self.root = _root(run.project, self.pkg).resolve()
        self.domain = getattr(run.project, "domain", None)
        self.copy, self.routes_dir, self.scores = self.dir / "_pkg", self.dir / "routes", self.dir / "scores"
        self.py = self.p.get("python") or sys.executable
        self.tick = float(self.p.get("tick_s", 5))
        self.lock = threading.RLock()        # state dict and its file
        self.pkg_lock = threading.Lock()     # the shared read-only copy
        self.judge_sem = threading.Semaphore(max(1, int(self.p.get("judge_parallel", 2))))
        self.running, self.waiting = 0, {}
        self.stops, self.paused, self.held, self.abort = {}, [], set(), False
        self.S: dict = {}
        self.seal_file, self.sealed_dir = Path(run.dir) / seal_kind.SEAL, Path(run.dir) / "scores"
        self.seal: dict = {}
        self.active: list[str] = []          # route ids of routes.json at this start, in file order
        self.said: set[str] = set()          # warnings that are logged once

    # ---- the sealed contract and routes
    def _rel(self, p: Path) -> str:
        p = Path(p).resolve()
        return p.relative_to(self.root).as_posix() if p.is_relative_to(self.root) else p.as_posix()

    def once(self, *a) -> None:
        s = " ".join(map(str, a))
        if s not in self.said:
            self.said.add(s)
            self.log(s)

    def _seal_save(self) -> None:
        with self.lock:
            jsave(self.seal_file, self.seal)

    def _seal_open(self) -> None:
        """Take the seal at the first start, check it at every later one. A changed result-defining field or route
        entry is refused; the budget, new routes and dropped routes are the owner's to change and are logged."""
        c, rj = jload(self.pkg / "contract.json"), jload(self.pkg / "routes.json")
        now = seal_kind.route_map(rj)
        if not isinstance(c, dict) or not isinstance(c.get("objective"), dict):
            raise StepFailed(f"solve: {self.pkg.name}/contract.json 读不出来或没有 objective")
        if not now:
            raise StepFailed(f"solve: {self.pkg.name}/routes.json 里没有路线")
        old = jload(self.seal_file)
        if isinstance(old, dict) and old.get("race") == self._rel(self.dir) and isinstance(old.get("routes"), dict):
            self.seal = old
            drift = seal_kind.lock_drift(old, c, rj)
            if drift:
                raise StepFailed(f"solve: 题目包的合同或路线卡在竞赛开始后被改过（{'、'.join(drift[:8])}）；竞赛中只允许改 contract.budget、"
                                 f"增删整条路线。把这些内容恢复成开赛时的样子（开赛时的原文在 {self._rel(self.seal_file)}），或用新的 pid 重新开赛")
            for rid in now:
                if rid not in old["routes"]:
                    old["routes"][rid] = now[rid]
                    self.log("ACCEPT new route", rid)
            for rid in [r for r in old["routes"] if r not in now]:
                del old["routes"][rid]           # dropped by the owner; adding it again later counts as a new route
                self.log("ACCEPT route removed from routes.json", rid)
        else:
            self.seal = {"v": 1, "race": self._rel(self.dir), "problem": self._rel(self.pkg), "contract": seal_kind.locked(c),
                         "budget": c.get("budget") if isinstance(c.get("budget"), dict) else {}, "routes": dict(now), "scores": {}}
            # a race continued from another step directory brings score files this seal has not seen: state.json is
            # all there is to vouch for them (arkit.artifacts.race checks them against it), so they are adopted
            for f in sorted(self.scores.iterdir()):
                if f.is_file() and seal_kind.SEALED_RE.match(f.name):
                    self._seal_score(f, save=False)
                    self.log("ADOPT score file written before this seal", f.name)
        self.active = [rid for rid in now if rid in self.seal["routes"]]
        self._budget_seen(c)
        self._seal_save()

    def _budget_seen(self, c: dict) -> None:
        b = c.get("budget") if isinstance(c.get("budget"), dict) else {}
        was = self.seal.get("budget") or {}
        if seal_kind.canon(b) != seal_kind.canon(was):
            diff = [f"{k}: {was.get(k)!r} -> {b.get(k)!r}" for k in sorted(set(was) | set(b)) if seal_kind.canon(was.get(k)) != seal_kind.canon(b.get(k))]
            self.log("ACCEPT budget change", "; ".join(diff)[:600])
            self.seal["budget"] = b
            self._seal_save()

    def lock_drift(self) -> list[str]:
        """result-defining content of contract.json / routes.json that differs from the seal right now"""
        return seal_kind.lock_drift(self.seal, jload(self.pkg / "contract.json"), jload(self.pkg / "routes.json"))

    def _pause(self, why: str) -> None:
        with self.lock:
            ctl = jload(self.dir / "control.json", {})
            ctl = ctl if isinstance(ctl, dict) else {}
            ctl.update(pause=True, pause_why=why)
            jsave(self.dir / "control.json", ctl)

    def contract(self) -> dict:
        """The sealed contract with the live budget. An edit of anything else never takes effect: it is logged and
        the race stops starting rounds until a human has looked (the same treatment as a changed evaluator)."""
        c, rj = jload(self.pkg / "contract.json"), jload(self.pkg / "routes.json")
        with self.lock:
            # a file that does not parse may be half-way through the owner's save: no verdict this time
            # (the binding moment, judge(), does treat it as drift)
            if isinstance(c, dict) and seal_kind.route_map(rj) is not None:
                drift = seal_kind.lock_drift(self.seal, c, rj)
                if drift:
                    why = "the problem package changed since the race started: " + ", ".join(drift[:8])
                    if not self.control().get("pause"):
                        self._pause(why)
                    self.once("DRIFT", why, "- the edit is not used; the race is paused")
                else:
                    self._budget_seen(c)
                    for rid in seal_kind.route_map(rj):
                        if rid not in self.seal["routes"]:
                            self.once("NOTE new route in routes.json:", rid, "- it starts with the next run of this step")
            return {**self.seal["contract"], "budget": dict(self.seal.get("budget") or {})}

    def routes(self) -> list[dict]:
        return [self.seal["routes"][rid] for rid in self.active]

    def route(self, rid: str) -> dict:
        return self.seal["routes"][rid]

    # ---- score files: each one is sealed (sha256 + a copy in the step directory) when it is written
    def _seal_score(self, f: Path, save: bool = True) -> None:
        with self.lock:
            self.sealed_dir.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(f, self.sealed_dir / f.name)
            self.seal["scores"][f.name] = seal_kind.file_sha(f)
            if save:
                self._seal_save()

    def _write_score(self, name: str, obj: dict) -> None:
        """sealed copy first, then scores/: an interruption in between leaves a file guard_scores() puts back"""
        with self.lock:
            self.sealed_dir.mkdir(parents=True, exist_ok=True)
            jsave(self.sealed_dir / name, obj)
            self.seal["scores"][name] = seal_kind.file_sha(self.sealed_dir / name)
            self._seal_save()
            shutil.copyfile(self.sealed_dir / name, self.scores / name)

    def guard_scores(self) -> list[str]:
        """Put scores/ back to what the orchestrator wrote: changed or deleted files are restored from the step
        directory, score files it never wrote are moved to scores/_foreign/. Returns what it had to touch."""
        hit = []
        with self.lock:
            for name, sha in self.seal["scores"].items():
                if seal_kind.file_sha(self.scores / name) != sha and seal_kind.file_sha(self.sealed_dir / name) == sha:
                    shutil.copyfile(self.sealed_dir / name, self.scores / name)
                    hit.append(name)
            for f in sorted(self.scores.iterdir()):
                if f.is_file() and seal_kind.SEALED_RE.match(f.name) and f.name not in self.seal["scores"]:
                    (self.scores / "_foreign").mkdir(exist_ok=True)
                    os.replace(f, self.scores / "_foreign" / f.name)
                    hit.append(f.name)
        if hit:
            self.log("TAMPER scores/ changed by someone else, restored:", ", ".join(hit[:8]))
            self.append("tamper.jsonl", {"t": time.strftime("%Y-%m-%d %H:%M:%S"), "files": [f"scores/{x}" for x in hit]})
        return hit

    def files(self, c: dict) -> dict[str, Path]:
        return judge.trusted_files(self.root, self.pkg, c, self.domain)

    def log(self, *a) -> None:
        s = " ".join(map(str, a))
        with self.lock:
            with open(self.dir / "race.log", "a", encoding="utf-8") as f:
                f.write(time.strftime("%m-%d %H:%M:%S ") + s + "\n")
        self.run.log(s)

    def save(self) -> None:
        with self.lock:
            jsave(self.dir / "state.json", self.S)

    def control(self) -> dict:
        """control.json as {"pause", "pause_why", "max_parallel", "hold": {rid: True}, "hold_engine": {name: True}}.
        The file is edited by hand: a value of the wrong type is ignored with one log line, never an exception."""
        f = self.dir / "control.json"
        c = jload(f)
        if not isinstance(c, dict):
            if f.is_file() and f.stat().st_size:
                self.once("CONTROL control.json is not a JSON object: ignored until it is fixed")
            return {}
        out: dict = {"pause_why": str(c.get("pause_why") or "")}
        for k in ("hold", "hold_engine"):
            v = c.get(k)
            if isinstance(v, dict):
                out[k] = {str(a): True for a, b in v.items() if b}
            elif isinstance(v, str):
                out[k] = {v: True}
            elif isinstance(v, list) and all(isinstance(x, str) for x in v):
                out[k] = dict.fromkeys(v, True)
            else:
                out[k] = {}
                if v is not None:
                    self.once(f"CONTROL control.json: {k} must be an object {{name: true}} or a list of names: ignored")
        v = c.get("pause")
        out["pause"] = v is True or (isinstance(v, int) and not isinstance(v, bool) and v != 0)
        if v is not None and not isinstance(v, (bool, int)):
            self.once("CONTROL control.json: pause must be true or false: ignored")
        v = c.get("max_parallel")
        if isinstance(v, int) and not isinstance(v, bool) and v > 0:
            out["max_parallel"] = v
        elif v not in (None, 0):
            self.once("CONTROL control.json: max_parallel must be a positive integer: ignored")
        return out

    def append(self, name: str, row: dict) -> None:
        with self.lock:
            with open(self.dir / name, "a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")

    # ---- single orchestrator per problem
    def _lock_on(self) -> None:
        lf = self.dir / "lock"
        cur, host = jload(lf, {}) or {}, socket.gethostname()
        if cur.get("pid") not in (None, os.getpid()):
            # on this machine the process table is the truth (a killed orchestrator must not block the resume);
            # a lock taken on another machine (shared disk) can only be judged by its heartbeat
            if cur.get("host") == host:
                held = util.pid_alive(cur["pid"], cur.get("start"))
            else:
                held = time.time() - lf.stat().st_mtime < 90
            if held:
                raise StepFailed(f"solve: 另一个编排器（进程 {cur.get('pid')}，主机 {cur.get('host') or '未知'}）正在跑 {self.pid}；"
                                 "等它结束，或先用 arkit stop 停掉它，再运行")
        jsave(lf, {"pid": os.getpid(), "start": util.proc_start(os.getpid()), "host": host,
                   "t": time.strftime("%Y-%m-%d %H:%M:%S")})
        self._beat = threading.Event()

        def beat():
            while not self._beat.wait(20):
                try:
                    os.utime(lf)
                except OSError:
                    pass
        threading.Thread(target=beat, daemon=True).start()

    def _lock_off(self) -> None:
        self._beat.set()
        (self.dir / "lock").unlink(missing_ok=True)

    # ---- package copy that routes read
    def sync_pkg(self, c: dict) -> list[str]:
        """repair runs/<pid>/_pkg from the trusted source; returns the files somebody had changed"""
        with self.pkg_lock:
            with self.lock:
                last = self.S.get("_pkg_last")
            tampered, cleaned, now = judge.sync_copy(self.files(c), self.copy, last)
            with self.lock:
                self.S["_pkg_last"] = now
        moved = sorted(a for a in set(last or {}) | set(now) if not judge.protected(a) and a not in judge.FREE[:2]
                       and (last or {}).get(a) != now.get(a)) if last is not None else []
        if moved:   # design.md and lit/ are reading material: a change is accepted, but never silently
            self.log("ACCEPT source reading material changed during the race:", ", ".join(moved[:8]))
        if tampered:
            self.log("TAMPER package copy changed, restored from the source:", ", ".join(tampered[:8]))
            self.append("tamper.jsonl", {"t": time.strftime("%Y-%m-%d %H:%M:%S"), "files": tampered})
        return tampered

    # ---- prompts
    def slots(self, c: dict) -> dict:
        s = dict(SLOT_DEFAULTS)
        for src in (jload(Path(self.domain) / "slots.json") if self.domain else None, c.get("prompt_slots")):
            if isinstance(src, dict):
                s.update({k: str(v) for k, v in src.items() if v})
        if not s["domain_line"] and self.domain and (Path(self.domain) / "domain.md").is_file():
            body = [x.strip() for x in (Path(self.domain) / "domain.md").read_text(encoding="utf-8", errors="replace").splitlines()]
            s["domain_line"] = next((x for x in body if x and not x.startswith(("#", "---", "<!--"))), "")[:200]
        return s

    def mapping(self, c: dict, b: dict) -> dict:
        s = self.slots(c)
        cores = os.cpu_count() or 4
        workers = int(((getattr(self.run.project, "config", None) or {}).get("compute") or {}).get("workers") or 0) or max(1, cores - 2)
        per = max(1, workers // max(1, int(b["max_parallel"])))
        lang = getattr(self.run.project, "language", None) or "zh"
        return {
            "DOMAIN_LINE": f"领域：{s['domain_line'].rstrip('。.')}。" if s["domain_line"] else "",
            "PACKAGES": f"有 {s['packages']} 等，" if s["packages"] else "",
            "METRIC_EXAMPLES": f"{s['metric_examples']}等" if s["metric_examples"] else "",
            "PROOF_EXAMPLES": s["proof_examples"],
            "COMPUTE_RULE": compute.rule_text(self.run.project).strip(),
            "LOCAL_COMPUTE": (f"- 本机：与用户和其他路线共用，本题最多 {b['max_parallel']} 条路线同时在跑。**你最多同时开 {per} 个进程**，"
                              "超了会把整台机器挤到没法用。multiprocessing 的入口要写在 `if __name__ == \"__main__\"` 下面"
                              "（Windows 和 macOS 只有 spawn 方式）。"),
            "LANGUAGE": LANG.get(lang, lang), "CHECKPOINT_EVERY": str(b["checkpoint_every"])}

    def paths(self, rid: str) -> dict:
        return {"__PY__": Path(self.py).as_posix(), "__PKG__": self.copy.as_posix(),
                "__ROUTE__": (self.routes_dir / rid).as_posix(), "__QID__": self.pid, "__PID__": self.pid}

    def round_prompt(self, c: dict, route: dict, n: int) -> str:
        """stable text first, changing text last (prompt-cache hits): common -> guidance (+paradigm) -> problem ->
        route card -> dynamic tail"""
        P, b, rid = HERE / "prompts", rules.budget(c, self.p), route["rid"]
        m = self.mapping(c, b)
        rd = lambda name: caps.render((P / name).read_text(encoding="utf-8"), m)
        guide = rd(f"guide_{route.get('guidance', 'none')}.md")
        if c.get("paradigm") and (P / f"paradigm_{c['paradigm']}.md").is_file():
            guide += "\n\n" + rd(f"paradigm_{c['paradigm']}.md")
        problem = (self.pkg / "problem.md").read_text(encoding="utf-8")
        rcard = (f"## 你的路线：{rid} — {route.get('title_zh') or route.get('title') or rid}\n类型：{route.get('kind', 'domain')}\n\n"
                 f"{route.get('card_zh') or route.get('card') or ''}\n")
        with self.lock:
            rs = dict(self.S["routes"][rid])
        tail = [f"## 本轮（动态信息）\n第 {n} 轮；本路线最多 {rs['max_rounds']} 轮。本轮时间盒 {b['round_minutes']} 分钟"
                f"（编排器在 {b['round_minutes'] + 10} 分钟时强停），token 目标 ≤ {int(b['tokens_per_round']) // 1000}k。"]
        if rs.get("incomplete"):
            tail.append(f"上一轮交付不齐（{rs['incomplete']}）：先补齐。")
        for fn in rs.get("feedback", []):
            tail.append(f"检查点反馈：读 __ROUTE__/{fn}（短文，读完再决定本轮方向；可以不同意，但要在 journal 里写理由）。")
        if rs.get("orch_score") is not None:
            tail.append(f"编排器独立复评的当前最好分：{rs['orch_score']}（tier {rs.get('orch_tier')}），以此为准。")
        if rs.get("judge_why"):
            tail.append(f"上一轮复评没有得到分数（{rs['judge_why']}）。")
        if n == 1:
            tail.append("第一轮：先读 __PKG__/lit/survey.md（细节在同目录 domain.md、cross.md） 和题面，建立 STATE.md 的初稿；不要在第一轮就把时间全花在调参上。"
                        if (self.pkg / "lit" / "survey.md").is_file() else
                        "第一轮：先读题面，建立 STATE.md 的初稿；不要在第一轮就把时间全花在调参上。")
        txt = "\n\n".join([rd("route_common.md"), guide, problem, rcard, "\n".join(tail)])
        for k, v in self.paths(rid).items():
            txt = txt.replace(k, v)
        return txt

    # ---- agent calls
    def _agent(self, key: str, role: str, task: str, rid: str, tier, timeout_s: int, profile) -> tuple[dict, str, float]:
        """returns (result, state, minutes); state is ok, failed or refused. Paused propagates, and so does a
        StepFailed whose status is in FATAL: in both cases the round does not count."""
        t = time.time()
        try:
            res = self.run.agent(key, role, task, workdir=self.routes_dir / rid, tier=tier if tier in TIERS else None,
                                 tries=1, timeout_s=timeout_s, profile=profile)
            state = "ok" if res.get("_status", "ok") == "ok" else str(res.get("_status"))
        except StepFailed as e:
            st = getattr(e, "status", "") or ""
            if st in FATAL:
                raise
            # time-boxed, killed or failed sessions still get checked: what was delivered counts
            res, state = {"text": "", "_usage": {}, "_detail": str(e)[:300]}, "refused" if st == "refused" else "failed"
        return res, state, round((time.time() - t) / 60, 1)

    def _traj(self, key: str, res: dict, dst: Path) -> int:
        """copy of the raw event log of one session; 0 when the engine does not tell where it is"""
        cand = [Path(x) for x in (res.get("_log"), res.get("log")) if x]
        if not cand:
            # the engine keeps <run.dir>/agents/<key>.t<n>.events.jsonl; the last turn of this key is the session
            stem = re.sub(r"[^A-Za-z0-9._-]+", "_", key).strip("._")
            d = Path(self.run.dir) / "agents"
            cand = sorted((f for f in (d.glob(f"{stem}.t*.events.jsonl") if d.is_dir() else ())),
                          key=lambda f: f.stat().st_mtime, reverse=True)[:1]
        for f in cand:
            if f.is_file():
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(f, dst)
                return dst.stat().st_size
        return 0

    def _tokens(self, rid: str, n: int, kind: str, res: dict, minutes: float, extra: dict) -> dict:
        u = res.get("_usage") or {}
        row = {"t": time.strftime("%Y-%m-%d %H:%M:%S"), "rid": rid, "round": n, "kind": kind,
               "input": u.get("input") or 0, "cache_create": u.get("cache_create") or 0, "cache_read": u.get("cache_read") or 0,
               "output": u.get("output") or 0, "cost_usd": u.get("cost_usd"), "minutes": minutes, **extra}
        self.append("tokens.jsonl", row)
        return row

    # ---- binding re-score
    def judge(self, c: dict, rid: str, n: int, tier) -> dict:
        k, why = judge.valid_tier(c, tier)
        if why:
            return {"value": None, "why": why}
        with self.judge_sem:
            files = self.files(c)
            drift = judge.source_drift(files, self.fp) + self.lock_drift()
            if drift:
                return {"value": None, "tier": k, "why": "judge failed: the problem package changed since the race started: " + ", ".join(drift[:6])}
            tampered = self.sync_pkg(c)
            keep = self.dir / "_judge_keep" / f"{rid}_r{n}"
            sc = judge.rescore(self.py, files, k, name=rid, keep=keep,
                               fill=lambda dst: judge.grab(self.routes_dir, rid, dst, others=(self.routes_dir / rid / "best" / "bound").is_dir()),
                               timeout_s=float(self.p.get("score_timeout_s", 1800)), bound_timeout_s=float(self.p.get("bound_timeout_s", 3600)))
        sc["tampered"] = tampered
        self._record(c, rid, n, sc, keep)
        return sc

    def _record(self, c: dict, rid: str, n: int, sc: dict, keep: Path) -> None:
        """scores/ is written here and only here: score_t<tier>_<rid>.json holds the route's best accepted re-score
        at that tier, with a copy of the scored solution, so a later overwrite of best/ cannot orphan the number"""
        k, v, obj = sc.get("tier"), sc.get("value"), c["objective"]
        own = jload(self.routes_dir / rid / "best" / "score.json")
        own = own["primary"].get("value") if isinstance(own, dict) and isinstance(own.get("primary"), dict) else None
        own = own if isinstance(own, (int, float)) and not isinstance(own, bool) else None
        sc["self_reported"] = own
        sc["self_mismatch"] = own is not None and (v is None or abs(own - v) > max(float(obj.get("noise") or 0), 1e-12))
        if sc["self_mismatch"]:
            self.log("SELF-REPORT MISMATCH", rid, f"r{n}", "self", own, "orchestrator", v)
        meta = {"by": "orchestrator", "rid": rid, "round": n, "tier": k, "t": time.strftime("%Y-%m-%d %H:%M:%S"),
                "accepted": v is not None, "why": sc.get("why"), "solution_sha256": sc.get("digest"), "self_reported": own}
        self.append("scores/rescoring.jsonl", {**meta, "value": v, "hash_ok": sc.get("hash_ok"), "bound": sc.get("bound"),
                                               "tampered": sc.get("tampered")})
        try:
            jsave(self.routes_dir / rid / "best" / "score_orch.json", {**meta, "value": v, "hash_ok": sc.get("hash_ok"), "bound": sc.get("bound")})
        except OSError:
            pass
        snap = self.scores / "solutions" / f"t{k}_{rid}"
        with self.lock:
            cur = self.S.setdefault("_scores", {}).setdefault(rid, {}).get(str(k))
            # "or the snapshot is missing": the same round judged again after an interruption between the state
            # entry and the snapshot must finish the job
            best = v is not None and (cur is None or rules.improved(v, cur["value"], 0, obj.get("better", "lower"))
                                      or (v == cur["value"] and not snap.is_dir()))
            if best:
                self.S["_scores"][rid][str(k)] = {"value": v, "round": n, "solution_sha256": sc.get("digest"),
                                                  "file": f"score_t{k}_{rid}.json"}
        if best:
            self._write_score(f"score_t{k}_{rid}.json", {**sc["score"], "_orch": meta})
            if keep.is_dir():
                judge.rmtree(snap) if snap.exists() else None
                snap.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(keep), str(snap))
            if sc.get("bound_full") is not None:
                self._write_score(f"bc_t{k}_{rid}.json", {**sc["bound_full"], "_orch": meta})
        if keep.exists():
            judge.rmtree(keep)
        sc.pop("score", None)
        sc.pop("bound_full", None)

    def baseline(self, c: dict) -> dict:
        """score_t<tier>_baseline.json for every contract tier: the tier's own baseline solution re-scored here when
        the package ships one (resolved exactly as the package check does), else the contract's value, marked as
        not re-scored. Another tier's baseline solution is never scored in its place."""
        tiers = sorted({int(t["tier"]) for t in c.get("tiers") or [] if str(t.get("tier", "")).lstrip("-").isdigit()} or {0})
        per = (c.get("baseline") or {}).get("per_tier") or {}
        files, out, obj = self.files(c), {}, c["objective"]
        sols = {k: d.resolve() for k, d in P.baseline_solutions(self.pkg, c).items()}
        if not P.tier_ids(c) and (self.pkg / "baseline" / "solution").is_dir():
            sols.setdefault(0, self.pkg / "baseline" / "solution")
        for k in tiers:
            declared = per.get(str(k), (c.get("baseline") or {}).get("score") if k == 0 else None)
            sol = sols.get(k)
            if sol is not None and not sol.is_relative_to(self.pkg):
                self.log("baseline", f"tier {k}", "solution path leaves the package, not used:", sol.name)
                sol = None
            meta = {"by": "orchestrator", "rid": "baseline", "tier": k, "t": time.strftime("%Y-%m-%d %H:%M:%S"), "contract_value": declared}
            if sol is not None:
                sc = judge.rescore(self.py, files, k, name="baseline", fill=lambda dst, s=sol: judge._copy_tree(s, dst / "baseline" / "solution"),
                                   timeout_s=float(self.p.get("score_timeout_s", 1800)))
                meta.update(source="rescored", solution=sol.relative_to(self.pkg).as_posix(), accepted=sc["value"] is not None, why=sc.get("why"))
                if sc["value"] is not None and isinstance(declared, (int, float)) and abs(sc["value"] - declared) > float(obj.get("noise") or 0):
                    meta["note"] = "re-scored value differs from the contract's baseline by more than the noise; the re-scored value is used"
                    self.log("BASELINE differs from contract", f"tier {k}", sc["value"], "vs", declared)
                body = sc.get("score") or {"primary": {"value": None}, "hash_ok": sc.get("hash_ok")}
                out[str(k)] = sc["value"] if sc["value"] is not None else None
            else:
                meta.update(source="contract", accepted=False,
                            note="not re-scored: the package ships no baseline solution for this tier; value copied from contract.baseline")
                body = {"primary": {"value": declared, "better": obj.get("better")}, "hash_ok": None, "tier": k}
                out[str(k)] = declared if isinstance(declared, (int, float)) else None
            self._write_score(f"score_t{k}_baseline.json", {**body, "_orch": meta})
            self.log("baseline", f"tier {k}", meta["source"], out[str(k)])
        return out

    def write_index(self) -> None:
        with self.lock:
            idx = {"pid": self.pid, "baseline": self.S.get("_baseline", {}), "best_per_route": self.S.get("_scores", {}),
                   "latest": {rid: {"tier": r.get("orch_tier"), "value": r.get("orch_score"), "round": r.get("round"),
                                    "why": r.get("judge_why")} for rid, r in self.S["routes"].items()},
                   "note": "written by the orchestrator from its own re-scoring; self-reported numbers are not used"}
        jsave(self.scores / "index.json", idx)

    # ---- one round
    def _round(self, rid: str) -> None:
        c, route = self.contract(), self.route(rid)
        b = rules.budget(c, self.p)
        pf = None
        with self.lock:
            rs = self.S["routes"][rid]
            if rs["st"] == "run":            # in flight when the orchestrator stopped: same round, same key
                n = rs["round"]
                pf = self.dir / "prompts" / f"{rid}_r{n}.md"
            else:
                n = rs["round"] + 1
        key = f"{rid}.r{n}"
        txt = pf.read_text(encoding="utf-8") if pf and pf.is_file() else self.round_prompt(c, route, n)
        (self.dir / "prompts").mkdir(exist_ok=True)
        (self.dir / "prompts" / f"{rid}_r{n}.md").write_text(txt, encoding="utf-8", newline="\n")
        with self.lock:
            if rs["st"] != "run":
                rs.update(st="run", round=n, t0=time.time(), key=key, engine=route.get("engine") or "default",
                          state0=deliver.state_sha(self.routes_dir / rid))
            t0, prev_patches = rs["t0"], (rs["hist"][-1].get("n_patches") if rs.get("hist") else 0)
            self.save()
        self.log("start", rid, f"r{n}", key)
        tier = route.get("tier") or ((b.get("models") or {}).get("route") or {}).get("tier")
        try:
            res, state, minutes = self._agent(key, "route", txt, rid, tier, (int(b["round_minutes"]) + 10) * 60, route.get("engine"))
        except (Paused, StepFailed) as e:
            with self.lock:                  # quota hold, gate, expired login, ...: the round did not happen
                rs.update(st="idle", round=n - 1)
                self.save()
            self.log("HOLD", rid, f"r{n}") if isinstance(e, Paused) else self.log("HALT", rid, f"r{n}", str(e)[:300])
            raise
        size = self._traj(key, res, self.dir / "traj" / rid / f"r{n}.jsonl")
        ck = deliver.check(self.routes_dir / rid, t0 - 60, n, strong=route.get("guidance") == "strong", prev_patches=prev_patches,
                           sha0=rs.get("state0"))
        tier_k = ck["hdr"].get("tier", "0")
        sc = self.judge(c, rid, n, tier_k)
        if str(sc.get("why") or "").startswith("judge failed"):   # infrastructure, not the route's fault: halt new rounds
            self.log("JUDGE DOWN", rid, f"r{n}", str(sc["why"])[:300])
            self._pause(f"re-scoring failed at {rid} r{n}: {str(sc['why'])[:300]}")
        row = self._tokens(rid, n, "round", res, minutes, {
            "state": state, "traj_bytes": size, "engine": route.get("engine") or "default", "orch_score": sc.get("value"),
            "tier": tier_k, "n_patches": ck["n_patches"], "claim_levels": ck["claim_levels"], "check_err": ck["err"]})
        with self.lock:
            rs.setdefault("hist", []).append({
                "round": n, "score": sc.get("value"), "tier": sc.get("tier", tier_k),
                "bound_gain": (sc.get("bound") or {}).get("bound_gain"), "judge_why": sc.get("why"),
                "self_reported": sc.get("self_reported"), "self_mismatch": sc.get("self_mismatch", False),
                "tampered": sc.get("tampered") or [], "pending": ck["hdr"].get("pending_hypotheses"),
                "status": ck["hdr"].get("status"), "n_patches": ck["n_patches"], "levels": ck["claim_levels"],
                "claim_status": ck["claim_status"], "agent": state,
                "tokens_in": row["input"] + row["cache_read"] + row["cache_create"], "tokens_eff": rules.eff(row),
                "tokens_out": row["output"], "err": ck["err"]})
            if sc.get("value") is not None:
                rs.update(orch_score=sc["value"], orch_tier=sc.get("tier"))
            rs["judge_why"] = sc.get("why") if sc.get("value") is None else None
            if (sc.get("bound") or {}).get("bound_gain") is not None:
                rs["orch_bound_gain"] = sc["bound"]["bound_gain"]
            rs.pop("incomplete", None)
            if ck["err"]:
                rs["incomplete"] = "；".join(ck["err"])
            rs["fails"] = rs.get("fails", 0) + 1 if state != "ok" else 0
            rs["st"] = "idle"
            logs = rules.decide(c, route, self.S, self.p)
            if rs["st"] != "done" and state == "refused":   # a safeguard refusal is final: no second try, no other model
                rs.update(st="done", why=f"模型拒绝了这条路线的任务，不重试：{res.get('_detail', '')[:120]}")
                logs.append(f"STOP {rid} {rs['why']}")
            if rs["st"] != "done" and rs["fails"] >= 2:
                rs.update(st="done", why=f"智能体会话连续 {rs['fails']} 轮失败：{res.get('_detail', '')[:120]}", stop_kind="sessions")
                logs.append(f"STOP {rid} {rs['why']}")
            base = (self.S.get("_baseline") or {}).get("0")
            logs += rules.good_enough(c, self.S, sc.get("value") if str(sc.get("tier")) == "0" else None, base, self.p)
            self.save()
            best = [r.get("orch_score") for r in self.S["routes"].values() if r.get("orch_score") is not None and r.get("orch_tier") == 0]
            better = c["objective"].get("better", "lower")
            self.run.note(phase="race", rounds=sum(len(r.get("hist", [])) for r in self.S["routes"].values()),
                          best_tier0=(min(best) if better == "lower" else max(best)) if best else None,
                          tokens_eff=round(rules.total_tokens(self.S)))
        self.log("end", rid, f"r{n}", state, "score", sc.get("value"), "tier", tier_k, "err", ck["err"] or "-",
                 f"in={row['input']}+{row['cache_read']}cr out={row['output']}")
        for line in logs:
            self.log(line)
        self.write_index()

    # ---- checkpoint review (guidance=strong): read-only reviewer, the orchestrator stores its reply
    def _review(self, rid: str) -> None:
        c = self.contract()
        b = rules.budget(c, self.p)
        with self.lock:
            rs = self.S["routes"][rid]
            n = rs["round"]
            rs["st"] = "reviewing"
            self.save()
        m = {**self.mapping(c, b), "ROUND": str(n)}
        txt = caps.render((HERE / "prompts" / "review.md").read_text(encoding="utf-8"), m)
        for k, v in self.paths(rid).items():
            txt = txt.replace(k, v)
        (self.dir / "prompts" / f"{rid}_rev{n}.md").write_text(txt, encoding="utf-8", newline="\n")
        self.log("review", rid, f"r{n}")
        key = f"{rid}.rev{n}"
        try:
            res, state, minutes = self._agent(key, "reviewer", txt, rid, ((b.get("models") or {}).get("reviewer") or {}).get("tier"), 20 * 60, None)
        except (Paused, StepFailed):
            with self.lock:
                rs["st"] = "review"
                self.save()
            raise
        size = self._traj(key, res, self.dir / "traj" / rid / f"rev{n}.jsonl")
        row = self._tokens(rid, n, "review", res, minutes, {"state": state, "traj_bytes": size})
        text = str(res.get("text") or "").strip()
        with self.lock:
            if text:
                (self.routes_dir / rid / f"review_r{n}.md").write_text(text[:6000] + "\n", encoding="utf-8", newline="\n")
                rs["feedback"] = [f"review_r{n}.md"]       # only the latest review is handed to the route
            else:
                self.log("review empty", rid, f"r{n}", state)
            self.S["_review_eff"] = self.S.get("_review_eff", 0) + rules.eff(row)
            rs["st"] = "idle"
            self.save()

    # ---- scheduling
    def _wait_slot(self, rid: str) -> str | None:
        """block until this route may start a session; None = go, else the reason it must not"""
        try:
            while True:
                c = self.contract()
                b, ctl, route = rules.budget(c, self.p), self.control(), self.route(rid)
                eng = route.get("engine") or "default"
                with self.lock:
                    rs = self.S["routes"][rid]
                    if rs["st"] == "done":
                        return "done"
                    if self.abort:
                        return "abort"
                    if ctl.get("pause"):
                        return "pause"
                    if rs["st"] != "run":    # a round in flight is always collected
                        if ctl.get("hold_engine", {}).get(eng):   # an engine put on hold ends its waiting routes
                            rs.update(st="done", why=f"{eng} 额度上限（control.hold_engine）")
                            self.save()
                            self.log("STOP", rid, rs["why"])
                            return "done"
                        if eng in self.held:
                            return "quota"
                        if ctl.get("hold", {}).get(rid):
                            return "hold"
                        if rules.total_tokens(self.S) > b["tokens_per_problem"]:
                            rules.stop_idle(self.S, "整题 token 上限")
                            rs.update(st="done", why="整题 token 上限")
                            self.save()
                            self.log("STOP ALL tokens_per_problem")
                            return "done"
                    self.waiting[rid] = (rs["round"], rid)
                    limit = int(ctl.get("max_parallel") or b["max_parallel"] or 1)
                    if self.running < max(1, limit) and min(self.waiting.values()) == self.waiting[rid]:   # fewest rounds first
                        self.running += 1
                        return None
                time.sleep(self.tick)
        finally:
            with self.lock:
                self.waiting.pop(rid, None)

    def _route(self, rid: str) -> None:
        try:
            while True:
                why = self._wait_slot(rid)
                if why:
                    if why != "done":
                        self.stops[rid] = why
                    return
                try:
                    with self.lock:
                        st = self.S["routes"][rid]["st"]
                    self._review(rid) if st in ("review", "reviewing") else self._round(rid)
                finally:
                    with self.lock:
                        self.running -= 1
        except Paused as e:
            with self.lock:
                self.paused.append(e)
                self.held.add(self.S["routes"][rid].get("engine") or "default")
                self.stops[rid] = "quota"
        except BaseException:
            self.abort = True    # the others finish their round and start nothing new
            raise

    # ---- whole race
    def go(self) -> dict:
        for d in (self.dir, self.routes_dir, self.scores):
            d.mkdir(parents=True, exist_ok=True)
        self._lock_on()
        try:
            self._seal_open()
            c, routes = self.contract(), self.routes()
            self.S = jload(self.dir / "state.json") or {"pid": self.pid, "routes": {}}
            if not self.S["routes"] and any((self.routes_dir / r["rid"] / "journal.jsonl").is_file()
                                            and (self.routes_dir / r["rid"] / "journal.jsonl").stat().st_size for r in routes):
                raise StepFailed(f"solve: runs/{self.pid}/routes 里已有路线成果但 state.json 丢了；先恢复 state.json 或换一个空的运行目录")
            for r in routes:
                self.S["routes"].setdefault(r["rid"], {"st": "idle", "round": 0, "max_rounds": rules.max_rounds(c, r, self.p), "hist": []})
                deliver.init_route(self.routes_dir / r["rid"], r.get("title_zh") or r.get("title") or r["rid"])
                caps.write_instructions(self.routes_dir / r["rid"], (HERE / "prompts" / "worker.md").read_text(encoding="utf-8"))
            for rid, rs in self.S["routes"].items():
                if rid not in {r["rid"] for r in routes} and rs["st"] != "done":
                    rs.update(st="done", why="路线已从 routes.json 移除")
            self.fp = self.run.step("pkg_fingerprint", lambda: judge.fingerprint(self.files(c)))
            drift = judge.source_drift(self.files(c), self.fp)
            if drift:
                raise StepFailed(f"solve: 题目包在竞赛开始后被改过（{', '.join(drift[:6])}）；复评不可信。恢复原包，或用新的 pid 重新开赛")
            self.sync_pkg(c)
            self.S.pop("_finished", None)
            self.save()
            self.log("orchestrator up", [r["rid"] for r in routes])
            self.guard_scores()
            base = self.run.step("baseline", lambda: self.baseline(c))
            if any(not (self.scores / f"score_t{k}_baseline.json").is_file() for k in base):
                base = self.baseline(c)
            self.S["_baseline"] = base
            self.save()
            todo = [r["rid"] for r in routes if self.S["routes"][r["rid"]]["st"] != "done"]
            if todo:
                self.run.parallel([lambda rid=rid: self._route(rid) for rid in todo], max_workers=len(todo))
        finally:
            if self.S.get("routes"):
                self.save()
            self._lock_off()
        left = [rid for rid, rs in self.S["routes"].items() if rs["st"] != "done"]
        if self.paused and left:
            raise self.paused[0]
        if left:
            ctl = self.control()
            why = "；".join(f"{rid}: {self.stops.get(rid, '?')}" for rid in left)
            raise Paused(f"solve {self.pid} 暂停（{why}）。control.json: pause={bool(ctl.get('pause'))} {ctl.get('pause_why', '')}"
                         f"；处理后把 runs/{self.pid}/control.json 里的 pause / hold 去掉，再运行同一个计划即可接着跑")
        self.guard_scores()
        if not any((self.S.get("_scores") or {}).values()):
            # nothing to hand on: the step must not count as done. Routes that stopped only because their sessions
            # failed get their remaining rounds back, so running the plan again is a real second try.
            why = "；".join(f"{rid}: {rs.get('why') or '?'}" for rid, rs in self.S["routes"].items())
            back = [rid for rid, rs in self.S["routes"].items() if rs.get("stop_kind") == "sessions" and rs["round"] < rs["max_rounds"]]
            for rid in back:
                self.S["routes"][rid].update(st="idle", fails=0, stop_kind=None)
            self.save()
            self.log("NO SCORE all routes stopped without a binding score;", "reopened: " + ", ".join(back) if back else "nothing to reopen")
            raise StepFailed(f"solve {self.pid}: 所有路线都已停止，但没有任何一条得到编排器复评认可的分数，本步不算完成。各路线停止原因：{why}。"
                             + (f"排除故障后再次运行同一个计划，因会话失败而停止的路线（{'、'.join(back)}）会接着跑。" if back else
                                f"各路线的轮数已用完：先看 runs/{self.pid}/race.log 和 routes/<rid>/ 找原因，再改路线或题目包、用新的 pid 重新开赛。"))
        self.S["_finished"] = True
        self.save()
        if (self.dir / "_judge_keep").is_dir() and not any((self.dir / "_judge_keep").iterdir()):
            (self.dir / "_judge_keep").rmdir()
        self.write_index()
        self.tokens_summary()
        self.log("all routes done")
        return self.summary(c)

    def tokens_summary(self) -> dict:
        rows = [json.loads(x) for x in (self.dir / "tokens.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()] \
            if (self.dir / "tokens.jsonl").is_file() else []
        agg: dict = {}
        for r in rows:
            a = agg.setdefault(r["rid"], {"rounds": 0, "input": 0, "cache_read": 0, "cache_create": 0, "output": 0, "cost": 0.0, "effective": 0.0})
            a["rounds"] += r["kind"] == "round"
            for k in ("input", "cache_read", "cache_create", "output"):
                a[k] += r.get(k) or 0
            a["cost"] += r.get("cost_usd") or 0
            a["effective"] += rules.eff(r)
        tot = {k: sum(a[k] for a in agg.values()) for k in ("input", "cache_read", "cache_create", "output", "cost", "effective")}
        out = {"per_round": rows, "per_route": agg, "per_problem": tot,
               "cache_hit": tot["cache_read"] / max(1, tot["input"] + tot["cache_read"] + tot["cache_create"]),
               "definition": "effective = input + cache_create + 0.1 * cache_read + output"}
        jsave(self.dir / "tokens_summary.json", out)
        return out

    def summary(self, c: dict) -> dict:
        better, t0 = c["objective"].get("better", "lower"), []
        routes = {}
        for rid, rs in self.S["routes"].items():
            s0 = (self.S.get("_scores", {}).get(rid) or {}).get("0")
            routes[rid] = {"rounds": rs["round"], "stop": rs.get("why"), "score": rs.get("orch_score"), "tier": rs.get("orch_tier"),
                           "best_tier0": s0["value"] if s0 else None}
            if s0:
                t0.append((s0["value"], rid))
        best = (min(t0) if better == "lower" else max(t0)) if t0 else None
        return {"pid": self.pid, "routes": routes, "best": {"rid": best[1], "tier": 0, "value": best[0]} if best else None,
                "baseline": self.S.get("_baseline", {}), "tokens_eff": round(rules.total_tokens(self.S))}


def run(run) -> dict:
    return Race(run).go()
