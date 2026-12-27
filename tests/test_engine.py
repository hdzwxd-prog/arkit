"""Run and the retry policy, with a fake adapter in place of the agent CLIs."""
import json
import sys
import threading
import time
from pathlib import Path

import pytest

from arkit import util
from arkit.config import Project
from arkit.engine import Paused, Policy, Run, StepFailed, decide, gates, holds, ledger, list_gates, release_hold, stage

SCHEMA = {"type": "object", "required": ["summary", "n"],
          "properties": {"summary": {"type": "string"}, "n": {"type": "integer"}}}
CARD = {"id": "fake", "roles": [{"role": "worker", "tier": "cheap", "access": "write"},
                                {"role": "reader", "tier": "strong", "access": "read"}]}


def usage(i=100, o=10):
    return {"input": i, "cache_create": 0, "cache_read": 0, "output": o, "cost_usd": 0.01}


def res(status="ok", text="", session="s1", reached=True, detail="", **kw):
    return {"status": status, "text": text, "session": session, "usage": usage(), "detail": detail,
            "returncode": 0, "seconds": 1.0, "log": "", "cli": "mock", "model": "m", "reached_model": reached, **kw}


class Fake:
    """Scripted adapter: each call takes the next entry; an entry is a result dict or a function(call) -> dict."""

    def __init__(self, *script):
        self.script, self.calls, self.lock = list(script), [], threading.Lock()

    def __call__(self, profile, workdir, prompt, **kw):
        with self.lock:
            call = {"profile": profile, "workdir": Path(workdir), "prompt": prompt, **kw}
            self.calls.append(call)
            step = self.script.pop(0) if len(self.script) > 1 else self.script[0]
        return step(call) if callable(step) else dict(step)


def writes(reply=None, files=(), **kw):
    """An adapter step that behaves like an agent: writes the reply file and other files, then ends ok."""
    def step(call):
        if reply is not None and call["env"]["ARKIT_REPLY"]:
            Path(call["env"]["ARKIT_REPLY"]).write_text(json.dumps(reply), encoding="utf-8")
        for f in files:
            (call["workdir"] / f).parent.mkdir(parents=True, exist_ok=True)
            (call["workdir"] / f).write_text("x", encoding="utf-8")
        return res(**kw)
    return step


@pytest.fixture
def project(tmp_path):
    (tmp_path / "arkit.toml").write_text('[roles]\ndefault = "mock"\n"fake.reader" = "second"\n'
                                         '[agents.second]\ncli = "mock"\nmax_parallel = 1\n', encoding="utf-8")
    return Project(tmp_path)


@pytest.fixture
def waits(monkeypatch):
    out = []
    monkeypatch.setattr(stage, "SLEEP", out.append)
    return out


def mk(project, name="r1", **kw):
    return Run(project, "fake", project.state / "plans" / "p" / "steps" / name, plan="p", step=name, card=CARD, **kw)


def use(monkeypatch, *script):
    f = Fake(*script)
    monkeypatch.setattr(stage, "call_adapter", f)
    return f


# ---------------------------------------------------------------- memoization and resume

def test_step_is_memoized_and_survives_a_new_run(project):
    n = []
    run = mk(project)
    assert run.step("a", lambda: n.append(1) or {"v": (1, 2)}) == {"v": [1, 2]}    # as it will come back from disk
    assert run.step("a", lambda: n.append(1) or {"v": 0}) == {"v": [1, 2]} and len(n) == 1
    again = mk(project)
    assert again.done("a") and not again.done("b")
    assert again.step("a", lambda: n.append(1)) == {"v": [1, 2]} and len(n) == 1
    with pytest.raises(StepFailed):
        run.step("bad", lambda: {1, 2})
    assert not mk(project).done("bad")


def test_resume_after_a_crash_in_the_middle(project):
    log = []

    def cap(run, crash):
        run.step("one", lambda: log.append("one") or 1)
        run.note(phase="two")
        if crash:
            raise KeyboardInterrupt  # the process is killed here
        return run.step("two", lambda: log.append("two") or 2) + run.step("one", lambda: 99)

    with pytest.raises(KeyboardInterrupt):
        cap(mk(project), True)
    assert cap(mk(project), False) == 3 and log == ["one", "two"]
    st = util.jload(project.state / "plans/p/steps/r1/state.json")
    assert set(st["keys"]) == {"one", "two"} and st["notes"] == {"phase": "two"} and st["cap"] == "fake"


def test_concurrent_keys_do_not_clobber_each_other(project):
    run, n = mk(project), []
    out = run.parallel([lambda i=i: run.step(f"k{i}", lambda: n.append(i) or i * i) for i in range(40)])
    assert out == [i * i for i in range(40)]
    same = run.parallel([lambda: run.step("same", lambda: time.sleep(0.05) or n.append("s") or 7)] * 8)
    assert same == [7] * 8 and n.count("s") == 1                               # one key asked 8 times runs once
    st = util.jload(project.state / "plans/p/steps/r1/state.json")
    assert len(st["keys"]) == 41 and all(st["keys"][f"k{i}"]["result"] == i * i for i in range(40))


def test_broken_state_falls_back_to_backup_and_never_restarts_silently(project):
    run = mk(project)
    run.step("a", lambda: 1)
    run.step("b", lambda: 2)
    f = project.state / "plans/p/steps/r1/state.json"
    f.write_text("{cut", encoding="utf-8")
    assert mk(project).done("a")                                               # from state.json.bak
    Path(str(f) + ".bak").write_text("{cut", encoding="utf-8")
    f.write_text("{cut", encoding="utf-8")
    with pytest.raises(StepFailed):
        mk(project)


def test_parallel_waits_for_all_and_paused_wins(project):
    run, done = mk(project), []

    def slow():
        time.sleep(0.3)
        done.append(1)
        return "slow"

    def boom():
        raise ValueError("first error")

    def pause():
        time.sleep(0.1)
        raise Paused("gate", ref="g")

    with pytest.raises(ValueError, match="first error"):
        run.parallel([slow, boom, lambda: 1 / 0])
    assert done == [1]                                                         # the others finished first
    with pytest.raises(Paused):
        run.parallel([boom, pause, slow])
    assert run.parallel([]) == [] and run.parallel([lambda: 1, lambda: 2], max_workers=1) == [1, 2]


def test_sh_is_memoized(project, tmp_path):
    run = mk(project)
    code = "import pathlib; p = pathlib.Path('n.txt'); p.write_text(p.read_text() + 'x' if p.exists() else 'x'); print('hi')"
    r = run.sh("tool", [sys.executable, "-c", code], cwd=tmp_path)
    assert r["rc"] == 0 and "hi" in r["out"]
    assert mk(project).sh("tool", [sys.executable, "-c", code], cwd=tmp_path) == r
    assert (tmp_path / "n.txt").read_text() == "x"                             # ran once
    with pytest.raises(StepFailed, match="退出码 2"):
        run.sh("bad", [sys.executable, "-c", "import sys; print('why'); sys.exit(2)"], cwd=tmp_path)
    assert run.sh("soft", [sys.executable, "-c", "import sys; sys.exit(2)"], cwd=tmp_path, check=False)["rc"] == 2
    with pytest.raises(StepFailed):
        run.sh("slow", [sys.executable, "-c", "import time; time.sleep(30)"], cwd=tmp_path, timeout_s=1)
    with pytest.raises(StepFailed, match="无法启动"):
        run.sh("none", ["arkit-no-such-program-xyz"], cwd=tmp_path)


def test_log_and_notes(project):
    run = mk(project)
    run.log("round 1 started")
    run.note(phase="race", round=1, best=0.5)
    run.note(round=2)
    st = util.jload(run.dir / "state.json")
    assert st["notes"] == {"phase": "race", "round": 2, "best": 0.5} and "round 1 started" in st["last_log"]
    assert "round 1 started" in (run.dir / "run.log").read_text(encoding="utf-8")


# ---------------------------------------------------------------- gates

def test_gate_pauses_then_returns_the_decision(project):
    def cap(run):
        run.step("before", lambda: 1)
        return run.gate("contract", title="确认合同", question="可以开始吗？", options=["go", "stop"],
                        files=["problems/p1/contract.json"], detail="d")

    with pytest.raises(Paused) as e:
        cap(mk(project))
    gid = "p.r1.contract"
    assert e.value.kind == "gate" and e.value.ref == gid
    g = util.jload(project.state / "gates" / f"{gid}.json")
    assert g["status"] == "pending" and g["options"] == ["go", "stop"] and g["files"] == ["problems/p1/contract.json"]
    assert [x["id"] for x in list_gates(project, status="pending")] == [gid]
    with pytest.raises(Paused):
        cap(mk(project))                                                       # still pending: pauses again
    with pytest.raises(ValueError):
        decide(project, gid, "maybe")
    with pytest.raises(KeyError):
        decide(project, "p.r1.nothing", "go")
    # a mistyped id leaves nothing behind: no lock file that a later listing or cleanup would trip over
    assert not [p.name for p in (project.state / "gates").iterdir() if "nothing" in p.name]
    assert decide(project, gid, "2", note="用户说先停")["choice"] == "stop"     # by number
    assert cap(mk(project)) == "stop" and list_gates(project, status="pending") == []
    with pytest.raises(ValueError):
        decide(project, gid, "go")                                             # the run may already have used it
    assert decide(project, gid, "go", force=True)["choice"] == "go"


def test_auto_gates_take_the_first_option(project):
    q = dict(title="t", question="q", options=["a", "b"])
    assert mk(project, auto_gates=["contract"]).gate("contract", **q) == "a"
    assert util.jload(project.state / "gates/p.r1.contract.json")["auto"] is True
    assert mk(project, auto_gates=["fake.x"]).gate("x", **q) == "a"
    assert mk(project, auto_gates=["*"]).gate("y", **q) == "a"
    with pytest.raises(Paused):
        mk(project, auto_gates=["contract"]).gate("other", **q)


# ---------------------------------------------------------------- agent calls

def test_agent_reply_file_roles_and_ledger(project, monkeypatch):
    f = use(monkeypatch, writes({"summary": "done", "n": 3}, files=["out/a.txt"], text='{"summary": "t", "n": 3}'))
    run, wd = mk(project), project.root / "wd"
    r = run.agent("ask", "worker", "Do the thing.", workdir=wd, schema=SCHEMA, need=["out/a.txt"])
    assert (r["summary"], r["n"], r["_status"], r["_session"]) == ("done", 3, "ok", "s1")
    assert r["_usage"]["calls"] == 1 and r["_usage"]["effective"] == 110
    c = f.calls[0]
    assert c["profile"]["name"] == "mock" and c["tier"] == "cheap" and c["access"] == "write"   # from the card
    assert c["session"] is None and c["log_dir"] == run.dir / "agents" and c["name"] == "ask.t1"
    assert c["env"]["ARKIT_CAP"] == "fake" and c["env"]["ARKIT_ROLE"] == "worker" and c["env"]["ARKIT_KEY"] == "ask"
    reply = Path(c["env"]["ARKIT_REPLY"])
    assert reply == wd.resolve() / ".arkit/replies/ask.json"                   # inside the agent's working directory
    assert c["prompt"].startswith("Do the thing.") and reply.as_posix() in c["prompt"]
    assert "write your reply as one JSON object to the file" in c["prompt"] and "- n (integer)" in c["prompt"]
    assert util.jload(c["env"]["ARKIT_CALL"])["task"] == "Do the thing."
    # memoized: a new Run does not call the adapter again
    assert mk(project).agent("ask", "worker", "Do the thing.", workdir=wd, schema=SCHEMA) == r and len(f.calls) == 1
    # a role mapped in [roles], explicit overrides, and read access replying in the final message
    r2 = run.agent("read", "reader", "Judge.", workdir=wd, schema=SCHEMA)
    assert f.calls[1]["profile"]["name"] == "second" and f.calls[1]["tier"] == "strong"
    assert f.calls[1]["access"] == "read" and f.calls[1]["env"]["ARKIT_REPLY"] == ""
    assert "end your final message with your reply" in f.calls[1]["prompt"] and r2["n"] == 3
    run.agent("free", "worker", "Say hi.", workdir=wd, tier="standard", access="full", profile="second",
              session="old", timeout_s=60, images=["a.png"])
    c = f.calls[2]
    assert (c["tier"], c["access"], c["session"], c["timeout_s"], c["images"]) == ("standard", "full", "old", 60, ("a.png",))
    assert c["profile"]["name"] == "second" and c["prompt"] == "Say hi."
    rows = ledger.rows(project, "p")
    assert [(x["role"], x["key"], x["status"]) for x in rows] == [("worker", "ask", "ok"), ("reader", "read", "ok"),
                                                                   ("worker", "free", "ok")]
    assert set(rows[0]) == set(ledger.FIELDS) and rows[0]["step"] == "r1" and rows[0]["cap"] == "fake"
    assert run.usage()["calls"] == 3 and mk(project).usage()["effective"] == 330
    with pytest.raises(StepFailed, match="nobody"):
        run.agent("x", "worker", "t", workdir=wd, profile="nobody")


def test_access_is_capped_by_the_project(tmp_path, monkeypatch):
    (tmp_path / "arkit.toml").write_text('[roles]\ndefault = "mock"\n[access]\nmax = "read"\n', encoding="utf-8")
    f = use(monkeypatch, res(text='ok {"summary": "s", "n": 1}'))
    mk(Project(tmp_path)).agent("a", "worker", "t", workdir=tmp_path / "wd", access="full", schema=SCHEMA)
    assert f.calls[0]["access"] == "read"


def test_reply_falls_back_to_the_last_json_in_the_text(project, monkeypatch):
    use(monkeypatch, res(text='I looked at {"x": 1}. Final: {"summary": "from text", "n": 2}'))
    r = mk(project).agent("a", "worker", "t", workdir=project.root / "wd", schema=SCHEMA)
    assert r["summary"] == "from text" and "text" not in r
    use(monkeypatch, res(text="plain words"))
    assert mk(project).agent("b", "worker", "t", workdir=project.root / "wd")["text"] == "plain words"


def test_follow_up_turn_names_what_is_missing(project, monkeypatch, waits):
    f = use(monkeypatch, writes({"summary": "s", "n": "three"}),                # wrong type, needed file missing
            writes({"summary": "s", "n": 3}, files=["made.txt"]))
    r = mk(project).agent("a", "worker", "Task text.", workdir=project.root / "wd", schema=SCHEMA, need=["made.txt"])
    assert r["n"] == 3 and r["_usage"]["calls"] == 2 and len(f.calls) == 2
    second = f.calls[1]
    assert second["session"] == "s1"                                           # resumed, not started over
    assert "$.n: expected integer" in second["prompt"] and "required file is missing: made.txt" in second["prompt"]
    assert "Task text." not in second["prompt"]


def test_follow_up_without_a_session_and_stale_reply(project, monkeypatch, waits):
    wd = project.root / "wd"
    f = use(monkeypatch, res(text="forgot", session=None), writes({"summary": "s", "n": 1}))
    stale = wd / ".arkit/replies/a.json"
    stale.parent.mkdir(parents=True)
    stale.write_text('{"summary": "stale from a killed run", "n": 0}', encoding="utf-8")
    r = mk(project).agent("a", "worker", "Task text.", workdir=wd, schema=SCHEMA)
    assert r["summary"] == "s"                                                 # the stale reply was not accepted
    assert f.calls[1]["session"] is None and f.calls[1]["prompt"].startswith("Task text.")
    assert "reply file" in f.calls[1]["prompt"] and "is missing" in f.calls[1]["prompt"]


def test_incomplete_counts_as_a_try_then_fails(project, monkeypatch, waits):
    f = use(monkeypatch, res(text="nothing useful"))
    with pytest.raises(StepFailed, match="试了 2 次"):
        mk(project).agent("a", "worker", "t", workdir=project.root / "wd", schema=SCHEMA)
    assert len(f.calls) == 4                                                   # 2 tries, one follow-up each
    assert [c["session"] for c in f.calls] == [None, "s1", None, "s1"]
    assert not mk(project).done("a") and len(ledger.rows(project)) == 4
    f = use(monkeypatch, res(text="nothing"))
    with pytest.raises(StepFailed):
        mk(project).agent("b", "worker", "t", workdir=project.root / "wd", need=["x.txt"], tries=1)
    assert len(f.calls) == 2


@pytest.mark.parametrize("status", ["refused", "auth", "denied", "budget"])
def test_terminal_statuses_fail_at_once(project, monkeypatch, waits, status):
    f = use(monkeypatch, res(status, detail="why"))
    with pytest.raises(StepFailed) as e:
        mk(project).agent("a", "worker", "t", workdir=project.root / "wd", tries=5)
    assert len(f.calls) == 1 and e.value.status == status and waits == []


def test_transient_backs_off_without_counting(project, monkeypatch, waits):
    f = use(monkeypatch, res("transient", session=None, reached=False), res("transient"), res("transient"),
            res(text="fine"))
    r = mk(project).agent("a", "worker", "Task text.", workdir=project.root / "wd", tries=1)
    assert r["text"] == "fine" and len(f.calls) == 4 and waits == [30, 60, 120]
    assert f.calls[1]["session"] is None and f.calls[1]["prompt"] == "Task text."      # nothing to resume yet
    assert f.calls[2]["session"] == "s1" and "temporary error" in f.calls[2]["prompt"]  # same session afterwards
    assert "Task text." in f.calls[2]["prompt"]
    assert [x["status"] for x in ledger.rows(project)] == ["transient"] * 3 + ["ok"]
    log = (project.state / "plans/p/steps/r1/run.log").read_text(encoding="utf-8")
    assert log.count("transient error #") == 3                                 # a failing loop is visible


def test_transient_is_capped(project, monkeypatch, waits):
    f = use(monkeypatch, res("transient"))
    run = mk(project, policy=Policy(transient_max=5, backoff_s=600))
    with pytest.raises(StepFailed, match="临时性错误"):
        run.agent("a", "worker", "t", workdir=project.root / "wd")
    assert len(f.calls) == 6 and waits == [600, 1200, 1800, 1800, 1800]        # capped at 30 min


def test_quota_holds_the_cli_and_pauses(project, monkeypatch, waits):
    f = use(monkeypatch, res("quota", detail="usage limit reached"), res(text="back"))
    wd = project.root / "wd"
    with pytest.raises(Paused) as e:
        mk(project).agent("a", "worker", "t", workdir=wd)
    assert e.value.kind == "hold" and len(f.calls) == 1
    h = util.jload(project.state / "holds" / "mock.json")
    assert h["cli"] == "mock" and h["until"] - time.time() > 19 * 60 and h["key"] == "a" and h["notice_zh"]
    assert [x["cli"] for x in holds(project)] == ["mock"]
    with pytest.raises(Paused):                                                # every new start of this CLI is held
        mk(project, "r2").agent("other", "worker", "t", workdir=wd)
    assert len(f.calls) == 1
    assert release_hold(project, "mock") and holds(project) == []
    assert mk(project).agent("a", "worker", "t", workdir=wd)["text"] == "back" and len(f.calls) == 2
    gates.set_hold(project, "mock", seconds=-1, why="expired")                 # an expired hold lifts itself
    assert mk(project).agent("b", "worker", "t", workdir=wd)["text"] == "back"
    assert not (project.state / "holds" / "mock.json").exists()


def test_unreached_model_is_retried_without_counting(project, monkeypatch, waits):
    f = use(monkeypatch, res("no_session", session=None, reached=False), res("error", session=None, reached=False),
            res(text="ok now"))
    r = mk(project).agent("a", "worker", "Task.", workdir=project.root / "wd", tries=1)
    assert r["text"] == "ok now" and [c["prompt"] for c in f.calls] == ["Task."] * 3
    f = use(monkeypatch, res("no_session", session=None, reached=False))
    with pytest.raises(StepFailed):
        mk(project).agent("b", "worker", "Task.", workdir=project.root / "wd", tries=1)
    assert len(f.calls) == 4                                                   # 3 free retries, then it counts


def test_resume_of_a_lost_session_starts_over(project, monkeypatch, waits):
    f = use(monkeypatch, res("no_session", session=None, reached=False), res(text="fresh"))
    r = mk(project).agent("a", "worker", "Task.", workdir=project.root / "wd", session="gone")
    assert r["text"] == "fresh" and [c["session"] for c in f.calls] == ["gone", None]


def test_too_large_continues_in_a_new_session(project, monkeypatch, waits):
    f = use(monkeypatch, res("too_large", detail="Request too large"), res(text="done"))
    r = mk(project).agent("a", "worker", "Task.", workdir=project.root / "wd")
    assert r["text"] == "done" and f.calls[1]["session"] is None
    assert f.calls[1]["prompt"].startswith("Task.") and "Continue from those files" in f.calls[1]["prompt"]
    f = use(monkeypatch, res("too_large"))
    with pytest.raises(StepFailed) as e:
        mk(project).agent("b", "worker", "Task.", workdir=project.root / "wd")
    assert len(f.calls) == 2 and e.value.status == "too_large"                 # it counts as a try


def test_killed_timeout_and_error(project, monkeypatch, waits):
    f = use(monkeypatch, res("killed"), res("timeout"), res("error", detail="boom"), res(text="done"))
    r = mk(project).agent("a", "worker", "Task.", workdir=project.root / "wd", tries=4)
    assert r["text"] == "done"
    assert f.calls[1]["session"] == "s1" and "interrupted" in f.calls[1]["prompt"]       # killed: resume and say so
    assert f.calls[2]["session"] is None and "only the deliverables" in f.calls[2]["prompt"]  # timeout: wrap up fresh
    assert f.calls[3]["session"] is None and f.calls[3]["prompt"] == "Task."             # error: plain retry
    f = use(monkeypatch, res("error", detail="boom"))
    with pytest.raises(StepFailed, match="boom"):
        mk(project).agent("b", "worker", "Task.", workdir=project.root / "wd", tries=3)
    assert len(f.calls) == 3


def test_adapter_crash_and_bad_schema_fail_loudly(project, monkeypatch):
    def broken(*a, **k):
        raise RuntimeError("adapter bug")
    monkeypatch.setattr(stage, "call_adapter", broken)
    with pytest.raises(StepFailed, match="adapter bug"):
        mk(project).agent("a", "worker", "t", workdir=project.root / "wd")
    with pytest.raises(StepFailed, match="回复格式"):
        mk(project).agent("b", "worker", "t", workdir=project.root / "wd", schema={"type": "objekt"})


def test_profile_semaphore_limits_parallel_calls(project, monkeypatch):
    live, peak, lock = [0], [0], threading.Lock()

    def slow(call):
        with lock:
            live[0] += 1
            peak[0] = max(peak[0], live[0])
        time.sleep(0.05)
        with lock:
            live[0] -= 1
        return res(text="x")

    use(monkeypatch, slow)
    run, wd = mk(project), project.root / "wd"
    run.parallel([lambda i=i: run.agent(f"k{i}", "reader", "t", workdir=wd) for i in range(6)])
    assert peak[0] == 1                                                        # [agents.second] max_parallel = 1
    assert run.usage()["calls"] == 6 and len(ledger.rows(project)) == 6


# ---------------------------------------------------------------- budget

def test_budget_gate(project, monkeypatch):
    f = use(monkeypatch, res(text="x"))                                        # 110 effective tokens per call
    wd = project.root / "wd"
    run = mk(project, budget={"tokens_max": 200})
    run.agent("a", "worker", "t", workdir=wd)
    run.agent("b", "worker", "t", workdir=wd)                                  # 220 used: over, seen before the next
    with pytest.raises(Paused) as e:
        run.agent("c", "worker", "t", workdir=wd)
    assert e.value.ref == "p._plan.budget.1" and len(f.calls) == 2
    g = list_gates(project, status="pending")[0]
    assert g["options"] == ["continue", "stop"] and "220" in g["question"]
    decide(project, g["id"], "continue")
    mk(project, budget={"tokens_max": 200}).agent("c", "worker", "t", workdir=wd)       # one more budget granted
    with pytest.raises(Paused) as e:                                           # 330 used: still inside 2 x 200
        [mk(project, "r2", budget={"tokens_max": 200}).agent(k, "worker", "t", workdir=wd) for k in "de"]
    assert e.value.ref == "p._plan.budget.2" and len(f.calls) == 4             # the plan's budget spans its steps
    decide(project, "p._plan.budget.2", "stop")
    with pytest.raises(StepFailed) as e:
        mk(project, "r2", budget={"tokens_max": 200}).agent("e", "worker", "t", workdir=wd)
    assert e.value.status == "budget" and len(f.calls) == 4
    # selftest style: auto gates never stop for the budget
    mk(project, "r3", budget={"tokens_max": 50}, auto_gates=["budget"]).agent("z", "worker", "t", workdir=wd)
    assert ledger.total(project, "p")["effective"] == 550


def test_the_wildcard_does_not_switch_the_token_limit_off(project, monkeypatch):
    """`*` answers the gates a capability opens; the limit the user set on spending is lifted only by its name."""
    f = use(monkeypatch, res(text="x"))
    wd = project.root / "wd"
    run = mk(project, budget={"tokens_max": 100}, auto_gates=["*"])
    run.agent("a", "worker", "t", workdir=wd)                                  # 110 used: over
    with pytest.raises(Paused) as e:
        run.agent("b", "worker", "t", workdir=wd)
    assert e.value.ref == "p._plan.budget.1" and len(f.calls) == 1
    assert run.gate("y", title="t", question="q", options=["a", "b"]) == "a"   # a capability's gate is still automatic


def test_project_budget_caps_too(tmp_path, monkeypatch):
    (tmp_path / "arkit.toml").write_text('[roles]\ndefault = "mock"\n[budget]\ntokens_max = 100\n', encoding="utf-8")
    use(monkeypatch, res(text="x"))
    run = mk(Project(tmp_path), budget={"tokens_max": 10_000})
    run.agent("a", "worker", "t", workdir=tmp_path / "wd")
    with pytest.raises(Paused):
        run.agent("b", "worker", "t", workdir=tmp_path / "wd")


def test_usage_table(project, monkeypatch):
    use(monkeypatch, res(text="x"))
    for step, role, key in (("s1", "worker", "a"), ("s1", "worker", "b"), ("s2", "reader", "c")):
        mk(project, step).agent(key, role, "t", workdir=project.root / "wd")
    t = ledger.table(project, "p", by=("step", "role"))
    assert [(r["step"], r["role"], r["calls"], r["effective"]) for r in t] == [("s1", "worker", 2, 220),
                                                                                 ("s2", "reader", 1, 110)]
    assert ledger.total(project)["cost_usd"] == pytest.approx(0.03) and ledger.rows(project, "other") == []


# ---------------------------------------------------------------- review findings

def test_parallel_calls_cannot_pass_the_budget_check_as_one(project, monkeypatch):
    def slow(call):                                                            # all of a batch are in flight together
        time.sleep(0.3)
        return res(text="x")

    f = use(monkeypatch, res(text="x"), slow)                                  # 110 effective tokens per call
    wd, budget = project.root / "wd", {"tokens_max": 400}
    run = mk(project, budget=budget)
    run.agent("first", "worker", "t", workdir=wd)
    batch = lambda r: r.parallel([lambda i=i: r.agent(f"k{i}", "worker", "t", workdir=wd) for i in range(6)])
    with pytest.raises(Paused) as e:
        batch(run)
    # running calls count at the mean of the booked ones: 110 + 3 x 110 is the last start below 400
    assert e.value.ref == "p._plan.budget.1" and len(f.calls) == 4
    g = list_gates(project, status="pending")[0]
    assert "估计" in g["question"] and "不会被打断" in g["detail"]
    assert run.budget_over() is None or run.budget_over()["cap"] == 400        # asked already or not over yet
    decide(project, g["id"], "continue")
    batch(mk(project, budget=budget))                                          # the three done ones are replayed
    assert len(f.calls) == 7 and ledger.total(project, "p")["effective"] == 770
    from arkit.engine import run as runmod
    assert not runmod._inflight.get((str(project.root), "p"))                  # every reservation was given back


def test_budget_overshoot_without_a_gate_is_reported_and_gates_the_next_start(project, monkeypatch):
    def slow(call):
        time.sleep(0.2)
        return res(text="x")

    f = use(monkeypatch, slow)
    run = mk(project, budget={"tokens_max": 100})
    # nothing is booked yet, so there is no mean to count the running calls with: all three start
    run.parallel([lambda i=i: run.agent(f"k{i}", "worker", "t", workdir=project.root / "wd") for i in range(3)])
    assert len(f.calls) == 3 and run.budget_over() == {"used": 330, "cap": 100}
    assert mk(project, budget={"tokens_max": 100}, auto_gates=["budget"]).budget_over() is None
    with pytest.raises(Paused) as e:
        mk(project, "r2", budget={"tokens_max": 100}).check_budget()           # what the executor does at a step start
    assert e.value.ref == "p._plan.budget.3"
    decide(project, "p._plan.budget.3", "continue")
    assert run.budget_over() is None and mk(project, "r2", budget={"tokens_max": 100}).check_budget() is False


def test_a_lone_surrogate_from_an_agent_cannot_break_the_state_file(project, monkeypatch):
    def broken(call):                                                          # a JSON reply with half an emoji
        Path(call["env"]["ARKIT_REPLY"]).write_text('{"summary": "ok \\ud83d end", "n": 1}', encoding="utf-8")
        return res(text='{"summary": "t\\udc00", "n": 2}')

    f = use(monkeypatch, broken, res(text='final \\ud83d {"summary": "x\\ud83d", "n": 3}'))
    wd = project.root / "wd"
    run = mk(project)
    r = run.agent("a", "worker", "task with \ud83d inside", workdir=wd, schema=SCHEMA)
    assert r["summary"] == "ok \ufffd end" and r["n"] == 1
    assert "\ufffd inside" in f.calls[0]["prompt"]
    r = run.agent("b", "reader", "t", workdir=wd, schema=SCHEMA)               # reply taken from the final text
    assert r["summary"] == "x\ufffd"
    assert run.step("c", lambda: {"s": "\udfff"}) == {"s": "\ufffd"}
    run.note(phase="p\ud800")
    run.log("line \ud83d")
    again = mk(project)                                                        # state.json was written and reads back
    assert again.agent("a", "worker", "t", workdir=wd, schema=SCHEMA)["summary"] == "ok \ufffd end"
    assert len(f.calls) == 2 and again.done("b") and again.done("c")


def test_broken_state_message_names_the_remedy(project):
    run = mk(project)
    run.step("a", lambda: 1)
    f = project.state / "plans/p/steps/r1/state.json"
    f.write_text("", encoding="utf-8")
    Path(str(f) + ".bak").unlink(missing_ok=True)
    with pytest.raises(StepFailed, match=r"arkit reset p r1 .*archive.*arkit run p"):
        mk(project)


def test_gate_answers_that_are_not_ascii_digits_are_refused_cleanly(project):
    with pytest.raises(Paused):
        mk(project).gate("g", title="t", question="q", options=["a", "b"])
    for bad in ("²", "٣", "0", "3", "", "A"):
        with pytest.raises(ValueError, match="选项必须是 a / b 之一"):
            decide(project, "p.r1.g", bad)
    assert decide(project, "p.r1.g", "1")["choice"] == "a"


def test_auto_answered_gate_is_logged_once(project):
    q = dict(title="冻结合同", question="q", options=["approve", "revise"])
    assert mk(project, auto_gates=["*"]).gate("contract", **q) == "approve"
    assert mk(project, auto_gates=["*"]).gate("contract", **q) == "approve"   # replay
    log = (project.state / "plans/p/steps/r1/run.log").read_text(encoding="utf-8")
    assert log.count("p.r1.contract") == 1 and "auto_gates" in log and "没有问用户" in log


def test_hold_notice_names_the_file_and_the_command(project):
    h = gates.set_hold(project, "mock", seconds=600, why="weekly limit")
    assert h["file"] == ".arkit/holds/mock.json" and (project.root / h["file"]).is_file()
    assert "arkit hold release mock" in h["notice_zh"] and h["file"] in h["notice_zh"]
    assert "本文件" not in h["notice_zh"]
    cli = pytest.importorskip("arkit.cli")
    assert cli.main(["hold", "--project", str(project.root)]) == 0
    assert cli.main(["hold", "release", "mock", "--project", str(project.root)]) == 0 and holds(project) == []
    assert cli.main(["hold", "release", "mock", "--project", str(project.root)]) == 2
