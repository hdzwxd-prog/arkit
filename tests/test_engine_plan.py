"""Plan executor, background worker and the mock CLI, with a small fake capability written by the test."""
import itertools
import json
import os
import sys
import time
from pathlib import Path

import pytest

from arkit import artifacts, caps, util
from arkit.config import Project
from arkit.engine import (AlreadyRunning, PlanError, approval_problem, bg, decide, ledger, list_gates, list_plans,
                          plan_status, resolve_outputs, run_cap, run_plan, stage)

_n = itertools.count()

CARD = {"title_zh": "测试能力", "title_en": "Fake",
        "inputs": [{"name": "src", "kind": "fkdir", "required": False}],
        "outputs": [{"name": "thing", "kind": "fkdir", "path": "out/{name}"}],
        "params": [{"name": "name", "type": "str"}, {"name": "sleep", "type": "float", "default": 0}],
        "roles": [{"role": "worker", "tier": "cheap", "access": "write"}], "resumable": True}

# What the fake capability does is chosen by params and by flag files in the project root, so that a second run
# of the same plan can behave differently from the first (the crash is gone, the slow tool is fast, ...).
CAP = r'''
import time
from pathlib import Path
from arkit import artifacts, util

def _check(path, project=None):
    return ([] if (path / "ok.txt").is_file() else ["缺 ok.txt"]) + (["有 BAD"] if (path / "BAD").exists() else [])

artifacts.register("fkdir", _check, "测试产物")     # also in a detached worker, which imports this module
SCHEMA = {"type": "object", "required": ["answer"], "properties": {"answer": {"type": "string"}}}

def check(project, inputs, params):
    return ["参数 name 不能是 forbidden"] if params.get("name") == "forbidden" else []

def run(run):
    p, root, sid = run.params, run.project.root, run.step_id
    def mark(tag):
        with util.FileLock(root / "calls.lock"):        # appends from parallel steps would lose lines on Windows
            with open(root / "calls.log", "a", encoding="utf-8") as h:
                h.write(f"{sid}:{tag}\n")
        return tag
    run.step("a", lambda: mark("a"))
    run.note(phase="after a")
    if p.get("meet"):                      # proves two steps run at the same time
        (root / f"meet_{sid}").write_text("x")
        t0 = time.time()
        while not (root / f"meet_{p['meet']}").exists():
            if time.time() - t0 > 20:
                raise RuntimeError("the other step never started")
            time.sleep(0.02)
    choice = run.gate("go", title="继续吗", question="q", options=["yes", "no"]) if p.get("gate") else "yes"
    answer = ""
    if p.get("agent"):
        answer = run.agent("ask", "worker", "Write made.txt and answer.", workdir=run.dir / "wd", schema=SCHEMA,
                           need=["made.txt"])["answer"]
    if (root / "CRASH").exists() and p.get("crash"):
        raise RuntimeError("boom in the middle")
    if (root / "SLOW").exists() and p.get("sleep"):
        (root / f"started_{sid}").write_text("x")
        time.sleep(float(p["sleep"]))
    run.step("b", lambda: mark("b"))
    out = run.outputs["thing"]
    out.mkdir(parents=True, exist_ok=True)
    src = run.inputs.get("src")
    (out / "ok.txt").write_text(f"{src.name if src else 'none'} {choice} {answer}", encoding="utf-8")
    if p.get("bad_output"):
        (out / "BAD").write_text("x")
    run.log("finished")
    return {"choice": choice, "answer": answer}
'''

MOCK = r'''
import json
from pathlib import Path

def respond(call):
    wd = Path(call["workdir"])
    (wd / "made.txt").write_text("made by " + call["role"], encoding="utf-8")
    if call["reply_path"]:
        Path(call["reply_path"]).parent.mkdir(parents=True, exist_ok=True)
        Path(call["reply_path"]).write_text(json.dumps({"answer": "42"}), encoding="utf-8")
    return "done"
'''


@pytest.fixture
def cap(tmp_path, monkeypatch):
    """A capability with a fresh id per test (module names are cached per process)."""
    cid = f"zzfake{next(_n)}_{os.getpid()}"
    base = tmp_path / "_caps"
    d = base / cid
    d.mkdir(parents=True)
    (d / "card.json").write_text(json.dumps({**CARD, "id": cid}, ensure_ascii=False), encoding="utf-8")
    (d / "cap.py").write_text(CAP, encoding="utf-8")
    (d / "mock.py").write_text(MOCK, encoding="utf-8")
    caps.add_path(base)
    monkeypatch.setenv("ARKIT_CAPS_PATH", str(base))        # a detached worker finds it the same way
    yield cid
    caps.__path__.remove(str(base.resolve()))
    for m in [m for m in sys.modules if cid in m]:
        del sys.modules[m]
    artifacts.unregister("fkdir")


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "proj"
    (root / "plans").mkdir(parents=True)
    (root / "arkit.toml").write_text('[project]\nname = "t"\n[roles]\ndefault = "mock"\n', encoding="utf-8")
    return Project(root)


def write_plan(project, steps, plan_id="p1", **extra):
    f = project.root / "plans" / f"{plan_id}.json"
    f.write_text(json.dumps({"plan_id": plan_id, "goal_zh": "测试", "steps": steps, **extra}, ensure_ascii=False),
                 encoding="utf-8")
    return plan_id


def calls(project):
    f = project.root / "calls.log"
    return sorted(f.read_text(encoding="utf-8").split()) if f.exists() else []


def states(st):
    return {k: v["state"] for k, v in st["steps"].items()}


def chain(cap, **s1):
    """s1 -> s2 (reads s1), and s3 on its own."""
    return [{"id": "s2", "cap": cap, "inputs": {"src": {"from": "s1.thing"}}, "params": {"name": "two"}},
            {"id": "s1", "cap": cap, "params": {"name": "one", **s1}},
            {"id": "s3", "cap": cap, "params": {"name": "three"}}]


# ---------------------------------------------------------------- ordering and outputs

def test_order_inputs_outputs_and_status(cap, project):
    pid = write_plan(project, chain(cap))
    st = run_plan(project, pid)
    assert st["status"] == "done" and states(st) == {"s1": "done", "s2": "done", "s3": "done"}
    assert st["steps"]["s1"]["outputs"] == {"thing": "out/one"} and st["steps"]["s1"]["summary"]["choice"] == "yes"
    assert (project.root / "out/two/ok.txt").read_text(encoding="utf-8").startswith("one ")   # s2 read s1's output
    assert calls(project) == sorted(f"s{i}:{t}" for i in "123" for t in "ab")
    ps = plan_status(project, pid)
    assert ps["status"] == "done" and [s["id"] for s in ps["steps"]] == ["s2", "s1", "s3"] and ps["goal_zh"] == "测试"
    assert ps["steps"][0]["notes"]["phase"] == "after a" and "finished" in ps["steps"][0]["log"][-1]
    assert ps["worker"]["alive"] is False and ps["gates"] == [] and ps["resume"] == "arkit run p1"
    assert (project.state / "plans/p1/steps/s1/state.json").is_file() and list_plans(project) == ["p1"]
    # a second run finds everything done and calls nothing
    assert run_plan(project, pid)["status"] == "done" and len(calls(project)) == 6
    # ... unless an output has disappeared: then that step is run again (its memoized keys make this cheap)
    (project.root / "out/three/ok.txt").unlink()
    (project.root / "out/three").rmdir()
    assert run_plan(project, pid)["status"] == "done" and (project.root / "out/three/ok.txt").is_file()
    assert len(calls(project)) == 6


def test_independent_steps_run_in_parallel(cap, project):
    pid = write_plan(project, [{"id": "x", "cap": cap, "params": {"name": "x", "meet": "y"}},
                               {"id": "y", "cap": cap, "params": {"name": "y", "meet": "x"}}])
    assert run_plan(project, pid)["status"] == "done"       # each waits for the other to have started


def test_plan_errors(cap, project):
    with pytest.raises(PlanError, match="找不到计划"):
        run_plan(project, "nope")
    with pytest.raises(PlanError, match="循环依赖"):
        run_plan(project, write_plan(project, [
            {"id": "a", "cap": cap, "inputs": {"src": {"from": "b.thing"}}, "params": {"name": "a"}},
            {"id": "b", "cap": cap, "inputs": {"src": {"from": "a.thing"}}, "params": {"name": "b"}}], "cyc"))
    with pytest.raises(PlanError, match="不存在的步骤"):
        run_plan(project, write_plan(project, [{"id": "a", "cap": cap, "inputs": {"src": {"from": "zz.thing"}}}], "p2"))
    with pytest.raises(PlanError, match="互不相同"):
        run_plan(project, write_plan(project, [{"id": "a", "cap": cap}, {"id": "a", "cap": cap}], "p3"))
    with pytest.raises(PlanError, match="没有步骤"):
        run_plan(project, write_plan(project, [{"id": "a", "cap": cap, "params": {"name": "a"}}], "p4"), only="b")


def test_step_level_failures_are_recorded_not_raised(cap, project):
    pid = write_plan(project, [
        {"id": "nocap", "cap": "zz_no_such_capability"},
        {"id": "noname", "cap": cap},                                              # {name} cannot be filled
        {"id": "nosrc", "cap": cap, "inputs": {"src": {"path": "missing/dir"}}, "params": {"name": "a"}},
        {"id": "badout", "cap": cap, "params": {"name": "b", "bad_output": True}},
        {"id": "precond", "cap": cap, "params": {"name": "forbidden"}},
        {"id": "wrongout", "cap": cap, "inputs": {"src": {"from": "fine.nothing"}}, "params": {"name": "c"}},
        {"id": "fine", "cap": cap, "inputs": {"src": {"path": "plans"}}, "params": {"name": "d"}}])
    st = run_plan(project, pid)
    s = st["steps"]
    assert st["status"] == "failed" and s["fine"]["state"] == "done"
    assert "没有名为" in s["nocap"]["error"] and "缺参数 name" in s["noname"]["error"]
    assert "不存在: missing/dir" in s["nosrc"]["error"] and "有 BAD" in s["badout"]["error"]
    assert "前提不满足" in s["precond"]["error"] and "forbidden" in s["precond"]["error"]
    assert "没有名为 'nothing' 的输出" in s["wrongout"]["error"]
    assert plan_status(project, pid)["steps"][0]["resume"] == "arkit run p1"


def test_output_placeholders_from_inputs_and_params(cap, project):
    card = {"inputs": [{"name": "problem", "kind": "problem"}, {"name": "card", "kind": "card"},
                       {"name": "final", "kind": "final"}],
            "outputs": [{"name": "race", "path": "runs/{pid}"}, {"name": "x", "path": "x/{card_id}/{step}/{k}"}]}
    ins = {"problem": project.root / "problems/p007", "card": project.root / "cards/c1.json"}
    out = resolve_outputs(project, card, {"k": 3}, ins, step="s9", plan="pl")
    assert out == {"race": project.root / "runs/p007", "x": project.root / "x/c1/s9/3"}
    assert resolve_outputs(project, card, {"k": 1, "pid": "mine"}, ins, step="s")["race"] == project.root / "runs/mine"
    assert resolve_outputs(project, {"outputs": [{"name": "s", "path": "s/{pid}"}],
                                     "inputs": [{"name": "final", "kind": "final"}]}, {},
                           {"final": project.root / "runs/p9/final"})["s"] == project.root / "s/p9"


# ---------------------------------------------------------------- failed / paused propagation, resume

def test_failed_step_stops_its_dependants_only(cap, project):
    pid = write_plan(project, chain(cap, crash=True))
    (project.root / "CRASH").write_text("x")
    st = run_plan(project, pid)
    assert st["status"] == "failed" and states(st) == {"s1": "failed", "s2": "pending", "s3": "done"}
    assert "RuntimeError: boom in the middle" in st["steps"]["s1"]["error"] and st["steps"]["s2"]["blocked_by"] == "s1"
    assert "Traceback" in (project.state / "plans/p1/steps/s1/error.txt").read_text(encoding="utf-8")
    assert not (project.root / "out/two").exists()
    assert calls(project) == ["s1:a", "s3:a", "s3:b"]
    # resume after the cause is gone: s1 continues after its memoized key, s3 is not touched, s2 now runs
    (project.root / "CRASH").unlink()
    st = run_plan(project, pid)
    assert st["status"] == "done" and "error" not in st["steps"]["s1"] and "blocked_by" not in st["steps"]["s2"]
    assert calls(project) == sorted(["s1:a", "s1:b", "s2:a", "s2:b", "s3:a", "s3:b"])


def test_gate_pauses_the_plan_and_decide_resumes(cap, project):
    pid = write_plan(project, chain(cap, gate=True))
    st = run_plan(project, pid)
    assert st["status"] == "paused" and states(st) == {"s1": "paused", "s2": "pending", "s3": "done"}
    assert st["steps"]["s1"]["paused_on"]["kind"] == "gate" and st["steps"]["s2"]["blocked_by"] == "s1"
    ps = plan_status(project, pid)
    assert [g["id"] for g in ps["gates"]] == ["p1.s1.go"] and ps["gates"][0]["options"] == ["yes", "no"]
    assert ps["steps"][1]["notes"]["waiting"] == "gate p1.s1.go"
    assert run_plan(project, pid)["status"] == "paused"                            # nothing decided yet
    decide(project, "p1.s1.go", "no", note="用户选了 no")
    st = run_plan(project, pid)
    assert st["status"] == "done" and st["steps"]["s1"]["summary"]["choice"] == "no"
    assert (project.root / "out/one/ok.txt").read_text(encoding="utf-8").split()[1] == "no"
    assert calls(project).count("s1:a") == 1 and list_gates(project, status="pending") == []


def test_auto_gates_and_only(cap, project):
    pid = write_plan(project, chain(cap, gate=True), auto_gates=["go"])
    st = run_plan(project, pid, only="s2")                                         # its input is not there yet
    assert st["status"] == "paused" and states(st) == {"s1": "pending", "s2": "pending", "s3": "pending"}
    assert st["steps"]["s2"]["blocked_by"] == "s1" and calls(project) == []
    st = run_plan(project, pid, only="s1")
    assert states(st) == {"s1": "done", "s2": "pending", "s3": "pending"} and st["status"] == "paused"
    assert run_plan(project, pid, only="s2")["steps"]["s2"]["state"] == "done"
    st = run_plan(project, pid)
    assert st["status"] == "done" and len(calls(project)) == 6


def test_run_cap_and_approval(cap, project):
    st = run_cap(project, cap, params={"name": "solo"}, inputs={"src": "plans"})
    assert st["status"] == "done" and st["steps"][cap]["outputs"] == {"thing": "out/solo"}
    pid = write_plan(project, [{"id": "a", "cap": cap, "params": {"name": "a"}}])
    assert "还没有用户批准" in approval_problem(project, pid)
    with pytest.raises(PlanError, match="批准"):
        run_plan(project, pid, require_approval=True)
    f = project.root / "plans/p1.json"
    util.jsave(project.state / "plans/p1/approval.json", {"sha256": util.sha256(f), "quote": "可以，开始吧"})
    assert approval_problem(project, pid) is None
    assert run_plan(project, pid, require_approval=True)["status"] == "done"
    f.write_text(f.read_text(encoding="utf-8").replace('"a"}', '"changed"}'), encoding="utf-8")
    assert "改过" in approval_problem(project, pid)


def test_second_worker_is_refused_while_one_runs(cap, project):
    pid = write_plan(project, [{"id": "a", "cap": cap, "params": {"name": "a"}}])
    held = util.FileLock(project.state / "plans/p1/worker.lock")
    assert held.acquire(blocking=False)
    try:
        with pytest.raises(AlreadyRunning):
            run_plan(project, pid)
    finally:
        held.release()
    assert run_plan(project, pid)["status"] == "done"


# ---------------------------------------------------------------- agent calls inside a plan

def test_quota_pauses_the_plan_and_resume_continues(cap, project, monkeypatch):
    script = [{"status": "quota", "detail": "weekly limit", "session": None, "usage": {}, "cli": "mock"}]

    def adapter(profile, workdir, prompt, **kw):
        if script:
            return script.pop(0)
        Path(kw["env"]["ARKIT_REPLY"]).write_text('{"answer": "late"}', encoding="utf-8")
        (Path(workdir) / "made.txt").write_text("x")
        return {"status": "ok", "text": "", "session": "s", "cli": "mock", "model": "m", "seconds": 2,
                "usage": {"input": 1000, "cache_create": 0, "cache_read": 5000, "output": 100, "cost_usd": None}}

    monkeypatch.setattr(stage, "call_adapter", adapter)
    pid = write_plan(project, chain(cap, agent=True))
    st = run_plan(project, pid)
    assert st["status"] == "paused" and st["steps"]["s1"]["paused_on"]["kind"] == "hold"
    assert states(st) == {"s1": "paused", "s2": "pending", "s3": "done"}
    ps = plan_status(project, pid)
    assert ps["holds"][0]["cli"] == "mock" and "weekly limit" in ps["holds"][0]["why"]
    assert run_plan(project, pid)["status"] == "paused"                            # still held: nothing is called
    assert len(ledger.rows(project, pid)) == 1
    (project.state / "holds/mock.json").unlink()                                   # the user releases the hold
    st = run_plan(project, pid)
    assert st["status"] == "done" and st["steps"]["s1"]["summary"]["answer"] == "late"
    ps = plan_status(project, pid)
    assert ps["usage"]["calls"] == 2 and ps["usage"]["effective"] == 1600 and ps["usage"]["cost_usd"] is None
    assert ps["steps"][1]["usage"]["calls"] == 2 and calls(project).count("s1:a") == 1


def test_offline_end_to_end_with_the_mock_cli(cap, project):
    pytest.importorskip("arkit.agents")
    pid = write_plan(project, chain(cap, agent=True, gate=True), budget={"tokens_max": 10_000_000})
    st = run_plan(project, pid)
    assert st["status"] == "paused"                                                # the gate comes before the agent
    decide(project, "p1.s1.go", "yes")
    st = run_plan(project, pid)
    assert st["status"] == "done", st["steps"]
    assert st["steps"]["s1"]["summary"] == {"choice": "yes", "answer": "42"}
    assert (project.state / "plans/p1/steps/s1/wd/made.txt").read_text(encoding="utf-8") == "made by worker"
    rows = ledger.rows(project, pid)
    assert len(rows) == 1 and rows[0]["cli"] == "mock" and rows[0]["status"] == "ok" and rows[0]["role"] == "worker"
    assert list((project.state / "plans/p1/steps/s1/agents").glob("ask.t1.prompt.md"))


def test_mock_cli_faults_follow_the_retry_policy(cap, project, monkeypatch):
    pytest.importorskip("arkit.agents")
    monkeypatch.setattr(stage, "SLEEP", lambda s: None)
    faults = project.root / "faults.json"
    faults.write_text(json.dumps({"ask": ["transient", "killed"]}), encoding="utf-8")
    monkeypatch.setenv("ARKIT_MOCK_FAULTS", str(faults))
    st = run_plan(project, write_plan(project, [{"id": "s1", "cap": cap, "params": {"name": "one", "agent": True}}]))
    assert st["status"] == "done", st["steps"]
    assert [r["status"] for r in ledger.rows(project, "p1")] == ["transient", "killed", "ok"]


# ---------------------------------------------------------------- the detached worker

def wait_for(cond, seconds=40):
    t0 = time.time()
    while not cond():
        assert time.time() - t0 < seconds, "timed out"
        time.sleep(0.1)


def test_background_worker_attach_stop_and_resume(cap, project):
    pid = write_plan(project, [{"id": "s1", "cap": cap, "params": {"name": "one", "sleep": 120}}])
    (project.root / "SLOW").write_text("x")
    r = bg.start(project, pid, module="arkit.engine")
    try:
        assert r["started"] and not r["attached"], r
        wait_for(lambda: (project.root / "started_s1").exists())                   # it is inside the step now
        w = bg.worker(project, pid)
        assert w["alive"] and w["state"] == "running" and w["pid"] != os.getpid() and w["start"]
        again = bg.start(project, pid, module="arkit.engine")                      # attach, never a second worker
        assert again["attached"] and not again["started"] and again["pid"] == w["pid"]
        with pytest.raises(AlreadyRunning):
            run_plan(project, pid)
        ps = plan_status(project, pid)
        assert ps["status"] == "running" and ps["steps"][0]["state"] == "running" and ps["worker"]["alive"]
        s = bg.stop(project, pid)
        assert s["was_alive"] and s["stopped"] and w["pid"] in s["pids"]
    finally:
        bg.stop(project, pid)
    assert not util.pid_alive(w["pid"]) and not bg.alive(project, pid)
    ps = plan_status(project, pid)
    assert ps["status"] == "stopped" and ps["steps"][0]["state"] == "pending" and ps["steps"][0]["interrupted"]
    assert calls(project) == ["s1:a"]
    # the same pid number with another start time is not our worker
    util.jsave(project.state / "plans/p1/worker.json", {"plan": pid, "state": "running", "pid": os.getpid(),
                                                        "start": "not the start time of this process"})
    assert not bg.alive(project, pid)
    # resume after the kill: the finished key is not run again, the rest is
    (project.root / "SLOW").unlink()
    st = run_plan(project, pid)
    assert st["status"] == "done" and calls(project) == ["s1:a", "s1:b"]
    assert "interrupted" not in st["steps"]["s1"] and not bg.alive(project, pid)


def test_worker_process_exit_codes(cap, project):
    pid = write_plan(project, [{"id": "s1", "cap": cap, "params": {"name": "one", "gate": True}}])
    env = {**os.environ, "PYTHONPATH": str(Path(util.__file__).resolve().parents[1]), "PYTHONUTF8": "1"}
    argv = [sys.executable, "-m", "arkit.engine", "_worker", pid]
    rc, out = util.run(argv, cwd=project.root, env=env, timeout=120)
    assert rc == 3, out                                                            # paused
    assert plan_status(project, pid)["status"] == "paused" and not bg.alive(project, pid)
    decide(project, "p1.s1.go", "yes")
    rc, out = util.run(argv, cwd=project.root, env=env, timeout=120)
    assert rc == 0, out
    rc, out = util.run([*argv[:-1], "no_such_plan"], cwd=project.root, env=env, timeout=120)
    assert rc == 2 and "找不到计划" in out
    r = bg.start(project, "no_such_plan", module="arkit.engine")                   # a start that fails says so
    assert not r["started"] and r["returncode"] == 2 and "找不到计划" in r["error"]


# ---------------------------------------------------------------- running a step again (review findings)

def archives(project, sid, pid="p1"):
    return sorted((project.state / "plans" / pid / "archive").glob(f"{sid}.*"))


def test_only_runs_a_finished_step_again_from_nothing_and_resumes_in_the_middle(cap, project):
    pytest.importorskip("arkit.agents")
    pid = write_plan(project, chain(cap, agent=True, gate=True, crash=True))
    assert run_plan(project, pid)["status"] == "paused"
    decide(project, "p1.s1.go", "yes")
    st = run_plan(project, pid)
    assert st["status"] == "done" and len(ledger.rows(project, pid)) == 1 and calls(project).count("s1:a") == 1
    # --only on a finished step: its memo, its decided gate and its outputs are moved away, so nothing is replayed
    st = run_plan(project, pid, only="s1")
    assert states(st) == {"s1": "paused", "s2": "pending", "s3": "done"} and st["status"] == "paused"
    assert [g["id"] for g in list_gates(project, status="pending")] == ["p1.s1.go"]      # asked again
    a1, a2 = archives(project, "s1"), archives(project, "s2")
    assert len(a1) == 1 and len(a2) == 1 and archives(project, "s3") == []
    assert util.jload(a1[0] / "memo/state.json")["keys"]["ask"]["st"] == "done"
    assert util.jload(a1[0] / "gates/p1.s1.go.json")["choice"] == "yes"
    assert (a1[0] / "outputs/out/one/ok.txt").is_file() and (a2[0] / "outputs/out/two/ok.txt").is_file()
    assert not (project.root / "out/two").exists()                                 # the stale dependant is gone too
    assert st["steps"]["s2"]["reset"]["archive"] == util.rel(a2[0], project.root)
    log = (project.state / "logs/p1.log").read_text(encoding="utf-8")
    assert "step s1 reset: run again on request (--only)" in log and "step s2 reset" in log
    # interrupted in the middle of the second run: the next --only continues it, it does not start a third run
    decide(project, "p1.s1.go", "yes")
    (project.root / "CRASH").write_text("x")
    st = run_plan(project, pid, only="s1")
    assert st["steps"]["s1"]["state"] == "failed" and len(ledger.rows(project, pid)) == 2
    (project.root / "CRASH").unlink()
    st = run_plan(project, pid, only="s1")
    assert states(st) == {"s1": "done", "s2": "pending", "s3": "done"} and len(archives(project, "s1")) == 1
    assert len(ledger.rows(project, pid)) == 2 and calls(project).count("s1:a") == 2
    st = run_plan(project, pid)                                                    # the dependant is made again
    assert st["status"] == "done" and calls(project).count("s2:b") == 2 and calls(project).count("s3:a") == 1
    assert (project.root / "out/two/ok.txt").read_text(encoding="utf-8").startswith("one yes")


def test_edited_step_and_its_dependants_run_again_with_the_new_params(cap, project):
    pid = write_plan(project, chain(cap))
    assert run_plan(project, pid)["status"] == "done" and len(calls(project)) == 6
    sig = util.jload(project.state / "plans/p1/state.json")["steps"]["s1"]["sig"]
    assert run_plan(project, pid)["steps"]["s1"]["sig"] == sig and len(calls(project)) == 6    # unchanged plan
    steps = chain(cap)
    steps[1]["params"]["name"] = "uno"                                             # the user edits s1 and re-approves
    write_plan(project, steps)
    # before the run: status must not call the plan finished, s1 and its reader s2 are to do again, s3 is not
    ps = plan_status(project, pid)
    assert {s["id"]: (s["state"], bool(s.get("changed"))) for s in ps["steps"]} == {
        "s1": ("pending", True), "s2": ("pending", True), "s3": ("done", False)}
    st = run_plan(project, pid)
    assert not any(s.get("changed") for s in plan_status(project, pid)["steps"])
    assert st["status"] == "done" and st["steps"]["s1"]["outputs"] == {"thing": "out/uno"}
    assert st["steps"]["s1"]["sig"] != sig
    assert (project.root / "out/uno/ok.txt").is_file() and not (project.root / "out/one").exists()
    assert (archives(project, "s1")[0] / "outputs/out/one/ok.txt").is_file()       # the old deliverable is kept
    assert (project.root / "out/two/ok.txt").read_text(encoding="utf-8").startswith("uno ")
    assert calls(project).count("s1:a") == 2 and calls(project).count("s2:a") == 2 and calls(project).count("s3:a") == 1
    # --only on the edited step resets it as well (it must not replay the memo of the old params)
    steps[1]["params"]["name"] = "eins"
    write_plan(project, steps)
    st = run_plan(project, pid, only="s1")
    assert states(st) == {"s1": "done", "s2": "pending", "s3": "done"} and (project.root / "out/eins/ok.txt").is_file()
    assert run_plan(project, pid)["status"] == "done" and calls(project).count("s2:a") == 3
    # a state file written before signatures existed is taken as unchanged
    f = project.state / "plans/p1/state.json"
    s = util.jload(f)
    for r in s["steps"].values():
        del r["sig"]
    util.jsave(f, s)
    n = len(calls(project))
    st = run_plan(project, pid)
    assert st["status"] == "done" and len(calls(project)) == n and "sig" in st["steps"]["s1"]


def test_reset_never_moves_what_the_user_gave(cap, project):
    given = project.root / "out/x"
    given.mkdir(parents=True)
    (given / "mine.txt").write_text("user file", encoding="utf-8")
    pid = write_plan(project, [{"id": "a", "cap": cap, "inputs": {"src": {"path": "out/x"}}, "params": {"name": "x"}}])
    assert run_plan(project, pid)["status"] == "done"                              # the step builds in place
    st = run_plan(project, pid, only="a")
    assert st["status"] == "done" and (given / "mine.txt").read_text(encoding="utf-8") == "user file"
    assert (archives(project, "a")[0] / "memo/state.json").is_file()
    assert not (archives(project, "a")[0] / "outputs").exists() and calls(project).count("a:a") == 2
    assert "left in place" in (project.state / "logs/p1.log").read_text(encoding="utf-8")


def test_unreadable_step_state_names_reset_and_reset_recovers(cap, project):
    cli = pytest.importorskip("arkit.cli")
    pid = write_plan(project, chain(cap, gate=True))
    assert run_plan(project, pid)["status"] == "paused"
    f = project.state / "plans/p1/steps/s1/state.json"
    for x in (f, Path(str(f) + ".bak")):
        x.write_bytes(f.read_bytes()[: f.stat().st_size // 2] if x == f else b"{cut")
    decide(project, "p1.s1.go", "yes")
    st = run_plan(project, pid)
    assert st["steps"]["s1"]["state"] == "failed" and "arkit reset p1 s1" in st["steps"]["s1"]["error"]
    held = util.FileLock(project.state / "plans/p1/worker.lock")
    assert held.acquire(blocking=False)
    try:
        assert cli.main(["reset", "p1", "s1", "--project", str(project.root)]) == 2        # a worker holds the plan
    finally:
        held.release()
    assert cli.main(["reset", "p1", "nope", "--project", str(project.root)]) == 2
    assert cli.main(["reset", "p1", "s1", "--project", str(project.root)]) == 0
    ps = plan_status(project, pid)
    assert ps["status"] == "stopped" and {s["id"]: s["state"] for s in ps["steps"]} == \
        {"s1": "pending", "s2": "pending", "s3": "done"}
    assert run_plan(project, pid)["status"] == "paused"                            # from nothing: the gate is asked
    decide(project, "p1.s1.go", "yes")
    assert run_plan(project, pid)["status"] == "done" and calls(project).count("s1:a") == 2


def test_stale_temporary_files_are_swept_when_a_step_starts(cap, project):
    out = project.root / "out/one"
    out.mkdir(parents=True)
    old = time.time() - 3600
    stale = [out / "contract.json.tmp62092_105652", out / "eval" / "HASHES.json.tmp76136_18068",
             project.state / "plans/p1/steps/s1/state.json.tmp1_2"]
    for p in stale:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("{half", encoding="utf-8")
        os.utime(p, (old, old))
    (out / "notes.tmp").write_text("not ours", encoding="utf-8")
    pid = write_plan(project, [{"id": "s1", "cap": cap, "params": {"name": "one"}}])
    assert run_plan(project, pid)["status"] == "done"
    assert not any(p.exists() for p in stale) and (out / "notes.tmp").is_file()
    assert sorted(util.sha256_tree(out)) == ["notes.tmp", "ok.txt"]


def test_budget_crossed_inside_a_step_is_recorded_and_asked_before_the_next_step(cap, project):
    pytest.importorskip("arkit.agents")
    pid = write_plan(project, [{"id": "s1", "cap": cap, "params": {"name": "one", "agent": True}},
                               {"id": "s2", "cap": cap, "inputs": {"src": {"from": "s1.thing"}},
                                "params": {"name": "two"}}], budget={"tokens_max": 1})
    st = run_plan(project, pid)
    used = ledger.total(project, pid)["effective"]
    assert used > 1 and st["steps"]["s1"]["state"] == "done"
    assert st["steps"]["s1"]["budget_over"] == {"used": used, "cap": 1}
    assert "token 预算已超出" in (project.state / "plans/p1/steps/s1/run.log").read_text(encoding="utf-8")
    assert st["status"] == "paused" and st["steps"]["s2"]["paused_on"]["ref"] == f"p1._plan.budget.{used}"
    assert calls(project).count("s2:a") == 0
    decide(project, f"p1._plan.budget.{used}", "continue")
    assert run_plan(project, pid)["status"] == "done"
