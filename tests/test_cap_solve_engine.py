"""The solve capability on the real engine and the real mock CLI (no stub Run): full race, then a quota pause in
the middle and resume. Skipped while the engine modules are not there."""
import json

import pytest

pytest.importorskip("arkit.engine.run")
pytest.importorskip("arkit.agents.mock")
pytest.importorskip("arkit.config")

from arkit import engine                                    # noqa: E402
from arkit.artifacts import race as race_kind               # noqa: E402
from arkit.caps.solve import cap                            # noqa: E402
from arkit.config import Project                            # noqa: E402

from test_cap_solve import R, jl, make_project, state      # noqa: E402

if not hasattr(engine, "Run") or engine.Paused is not cap.Paused:
    pytest.skip("engine stubbed by another test module", allow_module_level=True)


def real_run(root, pid, **params):
    proj = Project(root, {"roles": {"default": "mock"}, "agents": {"second": {"cli": "mock", "max_parallel": 2}}})
    return engine.Run(proj, "solve", root / ".arkit" / "plans" / "t" / "steps" / "s1",
                      inputs={"problem": root / "problems" / pid}, outputs={"race": root / "runs" / pid},
                      params={"tick_s": 0.01, **params}, plan="t", step="s1")


def test_full_race_on_real_engine(tmp_path):
    root, pid = make_project(tmp_path, [R("A"), R("B", kind="cross", guidance="strong", engine="second")])
    run = real_run(root, pid)
    assert cap.check(run.project, run.inputs, run.params) == []
    out = cap.run(run)
    d, S = root / "runs" / pid, state(root)
    assert S["_finished"] and [h["score"] for h in S["routes"]["A"]["hist"]] == [5.0, 4.0, 3.0]
    assert out["best"]["value"] == 2.0 and race_kind.check(d, run.project) == []
    assert json.loads((d / "scores" / "score_t0_baseline.json").read_text(encoding="utf-8"))["primary"]["value"] == 6.0
    rows = jl(d / "tokens.jsonl")
    assert all(r["traj_bytes"] > 0 for r in rows)            # the engine's event log of each session was found and copied
    assert '"key": "A.r1"' in (d / "traj" / "A" / "r1.jsonl").read_text(encoding="utf-8")
    assert (d / "routes" / "B" / "review_r1.md").is_file()
    assert run.usage()["calls"] >= 7 if "calls" in run.usage() else True


def test_quota_pause_and_resume_on_real_engine(tmp_path, monkeypatch):
    root, pid = make_project(tmp_path, [R("A")])
    faults = tmp_path / "faults.json"
    faults.write_text(json.dumps({"A.r2": ["quota"]}), encoding="utf-8")
    monkeypatch.setenv("ARKIT_MOCK_FAULTS", str(faults))
    with pytest.raises(engine.Paused):
        cap.run(real_run(root, pid))
    S = state(root)
    assert not S.get("_finished") and len(S["routes"]["A"]["hist"]) == 1
    with pytest.raises(engine.Paused):                       # the CLI is on hold: nothing is called, nothing is lost
        cap.run(real_run(root, pid))
    assert engine.release_hold(Project(root, {"roles": {"default": "mock"}}), "mock")
    cap.run(real_run(root, pid))
    S = state(root)
    assert S["_finished"] and [h["score"] for h in S["routes"]["A"]["hist"]] == [5.0, 4.0, 3.0]
    assert len(jl(root / "runs" / pid / "tokens.jsonl")) == 3


def test_expired_login_fails_the_step_and_the_same_plan_resumes(tmp_path, monkeypatch):
    """real engine + mock CLI: `auth` must not be swallowed into "route stopped", and nothing may be marked done"""
    root, pid = make_project(tmp_path, [R("A"), R("B")], budget={"rounds_max": 2})
    faults = tmp_path / "faults.json"
    faults.write_text(json.dumps({"*": ["auth"] * 8}), encoding="utf-8")
    monkeypatch.setenv("ARKIT_MOCK_FAULTS", str(faults))
    with pytest.raises(engine.StepFailed) as e:
        cap.run(real_run(root, pid))
    assert e.value.status == "auth"
    S = state(root)
    assert not S.get("_finished") and all(r["st"] == "idle" and r["round"] == 0 for r in S["routes"].values())
    assert race_kind.check(root / "runs" / pid, Project(root, {"roles": {"default": "mock"}})) != []
    monkeypatch.delenv("ARKIT_MOCK_FAULTS")
    out = cap.run(real_run(root, pid))
    assert state(root)["_finished"] and out["best"]["value"] == 4.0
    assert race_kind.check(root / "runs" / pid) == []          # the seal is found without the project argument too


def test_lock_of_a_dead_orchestrator_does_not_block_the_resume(tmp_path):
    """A killed run leaves runs/<pid>/lock behind; the next run on the same machine must start at once."""
    import os
    import socket
    import subprocess
    import sys as _sys

    from arkit import util
    root, pid = make_project(tmp_path, [R("A")])
    d = root / "runs" / pid
    d.mkdir(parents=True)
    child = subprocess.Popen([_sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        held = {"pid": child.pid, "start": util.proc_start(child.pid), "host": socket.gethostname()}
        (d / "lock").write_text(json.dumps(held), encoding="utf-8")
        with pytest.raises(cap.StepFailed, match="另一个编排器"):          # the holder is alive: refuse
            cap.run(real_run(root, pid))
    finally:
        child.kill()
        child.wait()
    assert not util.pid_alive(held["pid"], held["start"])
    out = cap.run(real_run(root, pid))                                  # the holder is dead: no 90 s wait
    assert out["best"]["value"] == 3.0 and not (d / "lock").exists()
    # a lock from another machine (shared disk) is judged by its heartbeat only
    (d / "lock").write_text(json.dumps({"pid": os.getpid() + 1, "host": "some-other-host"}), encoding="utf-8")
    with pytest.raises(cap.StepFailed, match="另一个编排器"):
        cap.run(real_run(root, pid))
