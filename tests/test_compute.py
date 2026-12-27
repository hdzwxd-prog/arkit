"""arkit.compute: real local shards, retry, resume, stop, and the ssh backend over a fake transport."""
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from arkit.compute import cli, jobs

SRC = str(Path(jobs.__file__).resolve().parents[2])

# One tiny script serves every test: it says who it is, optionally fails or hangs, and writes one result file.
WORK = r'''
import json, os, sys, time
from pathlib import Path
S, N, P = (int(os.environ.get(k, d)) for k, d in (("SHARD", 0), ("SHARDS", 1), ("PROCS", 1)))
mode = sys.argv[1] if len(sys.argv) > 1 else "ok"
Path("ran").mkdir(exist_ok=True)
with open(f"ran/{S}.txt", "a") as f: f.write("x")              # one mark per run of this shard
tries = len(Path(f"ran/{S}.txt").read_text())
print(f"case of shard {S}/{N} procs {P} blas {os.environ.get('OMP_NUM_THREADS')} try {tries}", flush=True)
if mode == "flaky" and S == 1 and tries == 1: sys.exit(3)       # fails once, then works
if mode == "bad" and S == 2: sys.exit(4)                        # always fails
if mode == "notone" and "user@one" in os.getcwd(): sys.exit(5)  # fails on one of the hosts, whichever part it is
if mode == "hang" and S >= 2 and not Path("go").exists():       # hangs until the file `go` is there
    Path(f"ran/{S}.pid").write_text(str(os.getpid()))
    time.sleep(600)
if mode == "noresult" or (mode == "skip2" and S == 2): sys.exit(0)   # ends well without writing its result
Path("out").mkdir(exist_ok=True)
Path(f"out/part_{S}.json").write_text(json.dumps({"shard": S, "of": N, "arg": sys.argv[2:]}))
print("far: end of the script's own making", flush=True)       # must not reach the spread's output
'''


@pytest.fixture
def work(tmp_path, monkeypatch):
    (tmp_path / "work.py").write_text(WORK, "utf-8")
    monkeypatch.setitem(jobs.TIMING, "poll", 0.2)
    monkeypatch.setitem(jobs.TIMING, "stop_poll", 0.1)
    return tmp_path


def run(work, cmd, n, results=("out/part_{shard}.json",), **kw):
    lines = []
    kw.setdefault("workers", 4)
    r = jobs.spread(cmd, n, work, list(results), out=lines.append, **kw)
    return r, lines


def marks(work, i):
    return len((work / "ran" / f"{i}.txt").read_text())


def test_local_spread_runs_all_shards(work):
    r, lines = run(work, "python work.py ok {shard} {nshards}", 4)
    assert r["ok"] and r["done"] == [0, 1, 2, 3] and r["failed"] == []
    assert r["results"] == [f"out/part_{i}.json" for i in range(4)]
    assert json.loads((work / "out/part_3.json").read_text()) == {"shard": 3, "of": 4, "arg": ["3", "4"]}
    assert lines[-1] == "far: end, 4 of 4 parts done"
    assert sum(l.startswith("far: end") for l in lines) == 1              # the wait idiom matches exactly once
    assert sorted(l for l in lines if " done after " in l) == [l for l in sorted(lines) if l.startswith("far: part")]
    assert len([l for l in lines if l.startswith("far: part") and "on local done after" in l]) == 4
    assert any(l.startswith("[local:2] case of shard 2/4 procs 1 blas 1") for l in lines)
    log = (work / ".arkit-jobs" / r["job"] / "logs" / "shard_2.try1.log").read_text("utf-8")
    assert "case of shard 2/4" in log and "# exit code 0" in log
    st = json.loads((work / ".arkit-jobs" / r["job"] / "state.json").read_text("utf-8"))
    assert st["status"] == "done" and st["dispatcher"] is None and st["shards"]["0"]["status"] == "done"


def test_procs_share_the_workers(work):
    r, lines = run(work, "python work.py", 2, workers=6)
    assert r["ok"] and any("procs 3" in l for l in lines)


def test_failing_shard_succeeds_on_retry(work):
    r, lines = run(work, "python work.py flaky", 3)
    assert r["ok"] and r["failed"] == [] and marks(work, 1) == 2 and marks(work, 0) == 1
    failed = [l for l in lines if l.startswith("far: part 1 on local FAILED")]
    assert len(failed) == 1 and "exit 3" in failed[0] and "try 2 of 2 follows" in failed[0] and "shard_1.try1.log" in failed[0]
    assert any(l.startswith("far: part 1 on local done") for l in lines)
    assert (work / ".arkit-jobs" / r["job"] / "logs" / "shard_1.try2.log").exists()
    assert lines[-1] == "far: end, 3 of 3 parts done"


def test_shard_failing_twice_is_named(work):
    r, lines = run(work, "python work.py bad", 4)
    assert not r["ok"] and r["failed"] == [2] and marks(work, 2) == 2
    assert lines[-1] == "far: end, 3 of 4 parts done, failed: [2]"
    # the next call redoes only the part that is missing
    r2, lines2 = run(work, "python work.py bad", 4)
    assert r2["skipped"] == [0, 1, 3] and r2["failed"] == [2] and marks(work, 0) == 1 and marks(work, 2) == 4


def test_missing_result_file_counts_as_failure(work):
    r, lines = run(work, "python work.py noresult", 1, tries=1)
    assert not r["ok"] and r["failed"] == [0]
    assert any("result file missing" in l for l in lines)


def test_stale_result_file_does_not_count(work):
    """A part that ends well without writing its result is not done because an older file is lying there."""
    (work / "out").mkdir()
    (work / "out/part_2.json").write_text("old", "utf-8")
    for fresh in (True, False):
        r, lines = run(work, "python work.py skip2", 3, fresh=fresh)
        assert not r["ok"] and r["done"] == [0, 1] and r["failed"] == [2], lines
        bad = [l for l in lines if l.startswith("far: part 2 on local FAILED")]
        assert len(bad) == 2 and all("not written by this run" in l for l in bad)
        assert lines[-1] == "far: end, 2 of 3 parts done, failed: [2]"
        assert (work / "out/part_2.json").read_text("utf-8") == "old"         # nothing of the user's is deleted
        (work / "out/part_0.json").unlink()
        (work / "out/part_1.json").unlink()
    r, lines = run(work, "python work.py ok", 3, fresh=True)                  # written anew over the old file: done
    assert r["ok"] and json.loads((work / "out/part_2.json").read_text())["shard"] == 2


def test_time_limit_ends_a_shard(work):
    # The limit is generous for the two healthy parts (a loaded machine takes seconds to start an interpreter),
    # and what is asserted about them does not depend on how fast they were.
    r, lines = run(work, "python work.py hang", 3, tries=1, timeout_s=10)
    assert 2 in r["failed"] and 2 not in r["done"] and set(r["done"]) <= {0, 1}
    assert any(l.startswith("far: part 2 on local FAILED") and "time limit" in l for l in lines)
    assert jobs.proc_token(int((work / "ran/2.pid").read_text())) is None


def test_resume_skips_done_and_redoes_lost_results(work):
    r, _ = run(work, "python work.py", 3)
    (work / "out/part_1.json").unlink()                                   # a result that went missing is computed again
    r2, lines = run(work, "python work.py", 3)
    assert r2["ok"] and r2["skipped"] == [0, 2] and r2["done"] == [1]
    assert marks(work, 0) == 1 and marks(work, 1) == 2
    assert "far: part 0 already done, skipped" in lines
    r3, _ = run(work, "python work.py", 3, fresh=True)
    assert r3["skipped"] == [] and marks(work, 0) == 2


def test_stop_in_the_middle_then_resume(work, capsys):
    """A spread in its own process is stopped while two parts hang; the next call only runs those two."""
    env = dict(os.environ, PYTHONPATH=SRC + os.pathsep + os.environ.get("PYTHONPATH", ""), ARKIT_WORKERS="4", PYTHONUTF8="1")
    cmdline = [sys.executable, "-m", "arkit.compute", "jobs", "spread", "python work.py hang", "out/part_{shard}.json", "-n", "4", "-C", str(work)]
    log = open(work / "spread.log", "wb")
    p = subprocess.Popen(cmdline, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=env)
    try:
        t_end = time.time() + 60
        while time.time() < t_end and not ((work / "ran/2.pid").exists() and (work / "ran/3.pid").exists()
                                           and (work / "out/part_0.json").exists() and (work / "out/part_1.json").exists()):
            time.sleep(0.1)
        pids = [int((work / f"ran/{i}.pid").read_text()) for i in (2, 3)]
        assert all(jobs.proc_token(x) for x in pids) and p.poll() is None
        with pytest.raises(jobs.JobBusy):                                  # the same job cannot be started twice
            jobs.spread("python work.py hang", 4, work, ["out/part_{shard}.json"], out=lambda l: None)
        capsys.readouterr()                                                # ... and on the command line that still ends the log
        assert cli.main(["jobs", "spread", "python work.py hang", "out/part_{shard}.json", "-n", "4", "-C", str(work)]) == 2
        assert capsys.readouterr().out.startswith("far: end, not started: ")
        said = []
        ended = jobs.stop(work, out=said.append)
        assert p.wait(30) == 1
    finally:
        if p.poll() is None:
            jobs.kill_tree(p.pid)
        log.close()
    assert len(ended) == 1 and said[0].startswith("far: job ") and "stopped" in said[0]
    t_end = time.time() + 10
    while time.time() < t_end and any(jobs.proc_token(x) for x in pids):
        time.sleep(0.1)
    assert not any(jobs.proc_token(x) for x in pids)                       # the hanging scripts are gone, whole tree
    text = (work / "spread.log").read_text("utf-8", "replace")
    assert text.rstrip().splitlines()[-1] == "far: end, 2 of 4 parts done, stopped"
    job = next(iter(ended))
    st = json.loads((work / ".arkit-jobs" / job / "state.json").read_text("utf-8"))
    assert st["status"] == "stopped" and st["shards"]["2"]["status"] == "stopped" and st["shards"]["0"]["status"] == "done"

    (work / "go").write_text("")                                          # now the two parts can finish
    r, lines = run(work, "python work.py hang", 4)
    assert r["job"] == job and r["ok"] and r["skipped"] == [0, 1] and r["done"] == [2, 3]
    assert marks(work, 0) == 1 and marks(work, 2) == 2
    assert lines[-1] == "far: end, 4 of 4 parts done"
    assert jobs.clean(work, out=lambda l: None) and not (work / ".arkit-jobs").exists()
    assert (work / "out/part_3.json").exists()                            # results are the user's and stay


def test_stop_ends_left_over_processes_of_a_dead_dispatcher(work):
    """The record is enough to end a part whose dispatcher died; a recorded pid with another start time is left alone."""
    p = jobs.popen([sys.executable, "-c", "import time; time.sleep(600)"])
    me = os.getpid()
    sdir = work / ".arkit-jobs" / "orphan"
    jobs._jsave(sdir / "state.json", {"job": "orphan", "backend": "local", "status": "running", "dispatcher": {"pid": 1, "token": "gone"},
                                      "procs": {"0": {"pid": p.pid, "token": jobs.proc_token(p.pid), "host": "local"},
                                                "1": {"pid": me, "token": "somebody else's start time", "host": "local"}}})
    try:
        assert jobs.stop(work, "orphan", out=lambda l: None) == {"orphan": 1}
        assert p.wait(10) is not None
    finally:
        jobs.kill_tree(p.pid)
    assert jobs.proc_token(me)                                             # this test process was not touched
    assert json.loads((sdir / "state.json").read_text())["status"] == "stopped"


def test_bad_arguments(work):
    for bad in (["../x.json"], ["out/$(rm -rf x)"], ["/abs/x"], ["a b"]):
        with pytest.raises(ValueError):
            jobs.spread("python work.py", 1, work, bad, out=lambda l: None)
    with pytest.raises(ValueError):
        jobs.spread("python work.py", 1, work, [], push=["nothing_here"], out=lambda l: None)
    with pytest.raises(ValueError):
        jobs.compute_config({"compute": {"backend": "slurm"}})
    with pytest.raises(ValueError):
        jobs.compute_config({"compute": {"backend": "ssh"}})


def test_config_from_arkit_toml_and_load(work):
    (work / "arkit.toml").write_text('[project]\nname = "t"\n[compute]\nbackend = "local"\nworkers = 3\n', "utf-8")
    sub = work / "a" / "b"
    sub.mkdir(parents=True)
    assert jobs.compute_config(cwd=sub)["workers"] == 3
    assert jobs.compute_config({"project": {"name": "t"}})["backend"] == "local"      # a config without [compute]
    row, = jobs.load(sub)
    assert row["host"] == "local" and row["answers"] and row["slots"] == 3 and row["cores"] >= 1
    busy, cores, mem = jobs.local_load()
    assert cores >= 1 and (busy is None or 0 <= busy <= cores) and (mem is None or 0 <= mem <= 100)
    assert jobs.local_workers({"workers": 0}, (None, 8, None)) == 6
    assert jobs.local_workers({"workers": 0}, (7, 8, None)) == 1
    assert jobs.proc_token(os.getpid()) and jobs.proc_token(os.getpid()) == jobs.proc_token(os.getpid())


def test_cli(work, capsys):
    import argparse
    ap = argparse.ArgumentParser(prog="arkit")
    cli.register(ap.add_subparsers(dest="cmd"))                            # the way the top-level command finds it
    a = ap.parse_args(["jobs", "spread", "python work.py", "out/part_{shard}.json", "-n", "2", "-C", str(work)])
    assert a.func(a) == 0
    out = capsys.readouterr().out
    assert out.rstrip().splitlines()[-1] == "far: end, 2 of 2 parts done"
    assert cli.main(["jobs", "load", "-C", str(work)]) == 0 and "local:" in capsys.readouterr().out
    assert cli.main(["jobs", "spread", "python work.py bad", "out/part_{shard}.json", "-n", "3", "--tries", "1", "-C", str(work)]) == 1
    capsys.readouterr()
    for bad in (["../x", "-C", str(work)], [str(work / "abs_{shard}.json"), "-C", str(work)], ["x", "-C", str(work / "nodir")]):
        assert cli.main(["jobs", "spread", "python work.py", *bad]) == 2
        io = capsys.readouterr()                                           # a log waited on for `far: end` still ends
        assert io.out.startswith("far: end, not started: ") and len(io.out.splitlines()) == 1 and "arkit jobs:" in io.err
    assert cli.main(["jobs", "clean", "-C", str(work), "--name", "none"]) == 0 and "far: end" not in capsys.readouterr().out
    assert cli.main(["jobs", "stop", "-C", str(work)]) == 0
    assert cli.main(["jobs", "clean", "-C", str(work)]) == 0 and not (work / ".arkit-jobs").exists()
    capsys.readouterr()
    assert cli.main(["jobs", "rule", "-C", str(work)]) == 0
    text = capsys.readouterr().out.strip()
    assert text == jobs.rule_text(cwd=work)
    (work / "p_ok.md").write_text("Task.\n\n" + text + "\n", "utf-8")
    (work / "p_old.md").write_text("Task.\n\nParallel computing (mandatory): an older wording.\n", "utf-8")
    assert cli.main(["jobs", "rule", "-C", str(work), "--check", str(work / "p_ok.md")]) == 0
    assert cli.main(["jobs", "rule", "-C", str(work), "--check", str(work / "p_ok.md"), str(work / "p_old.md")]) == 1


def test_rule_text():
    local = jobs.rule_text({"compute": {"backend": "local", "workers": 0}})
    assert local.startswith(jobs.RULE_HEAD) and "{{" not in local and "\n" not in local
    for must in ("time one or two cases", "two minutes", "start together", "`far: end`", "guessed sleep", "30 minutes",
                 "first add parallelism, then change the algorithm, then reduce to a sufficient size", "SHARD", "{shard}",
                 "arkit jobs spread", "arkit jobs stop", "one BLAS thread", "all free cores but two"):
        assert must in local, must
    assert "at most 12 worker processes" in jobs.rule_text({"compute": {"workers": 12}})
    ssh = jobs.rule_text({"compute": {"backend": "ssh", "hosts": {"n1": {"ssh": "u@h"}, "n2": {}}}}, arkit="python -m arkit")
    assert "2 compute host(s)" in ssh and "n1, n2" in ssh and "--push <path>" in ssh and "python -m arkit jobs spread" in ssh
    assert "u@h" not in ssh                                               # the label, not the login
    assert jobs.has_rule("intro\n" + local, {"compute": {}}) and not jobs.has_rule("intro\n" + ssh, {"compute": {}})


def test_rule_names_a_command_the_agent_can_start(work):
    """An install puts nothing on PATH, so the paragraph must not rely on a bare `arkit`."""
    import re
    text = jobs.rule_text({"compute": {}})
    names = set(re.findall(r"`([^`]*?) jobs (?:spread|stop|clean|load)\b", text))
    assert names == {jobs.arkit_command()} and names != {"arkit"}
    assert Path(sys.executable).as_posix() in jobs.arkit_command() and "\\" not in jobs.arkit_command()
    env = dict(os.environ, PYTHONPATH=SRC + os.pathsep + os.environ.get("PYTHONPATH", ""), PYTHONUTF8="1")
    try:
        from arkit.agents import base                                     # the environment an agent's shell really gets
        env = dict(base.child_env("mock", {}), PYTHONPATH=env["PYTHONPATH"], PYTHONUTF8="1")
    except Exception:
        pass
    env["PATH"] = os.pathsep.join(d for d in env.get("PATH", "").split(os.pathsep) if not shutil.which("arkit", path=d))
    cmd = f'{names.pop()} jobs spread "python work.py" "out/part_{{shard}}.json" -n 2'
    bash = shutil.which("bash") if os.name == "nt" else None
    shells = [None] + ([bash] if bash and "system32" not in bash.lower() else [])      # not the WSL launcher
    for sh in shells:                                                     # the platform's shell, and bash on Windows
        p = subprocess.run(cmd if sh is None else [sh, "-c", cmd], shell=sh is None, cwd=work, env=env, capture_output=True,
                           text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, timeout=120)
        assert p.returncode == 0 and p.stdout.rstrip().splitlines()[-1] == "far: end, 2 of 2 parts done", (sh, p.stdout, p.stderr)


# ---------------------------------------------------------------------------------------------- ssh backend

def _sh():
    p = shutil.which("sh") or shutil.which("bash")
    if not p or not shutil.which("tar") or (os.name == "nt" and "system32" in p.lower()):
        pytest.skip("no POSIX shell with tar to play the remote host")
    return p


class FakeSsh:
    """Plays the hosts on this machine: each ssh destination is a directory, the remote command runs there in sh."""

    def __init__(self, home: Path, down=(), fail_first=()):
        self.home, self.down, self.fail_first, self.sh = home, set(down), list(fail_first), _sh()
        self.calls, self.lock = [], threading.Lock()

    def popen(self, dest, remote_cmd, **kw):
        with self.lock:
            self.calls.append((dest, remote_cmd))
            lost = dest in self.down
            if not lost and "exec " in remote_cmd and dest in self.fail_first:     # the link breaks once while a part runs
                self.fail_first.remove(dest)
                lost = True
        (self.home / dest).mkdir(parents=True, exist_ok=True)
        return jobs.popen([self.sh, "-c", "exit 255" if lost else remote_cmd], cwd=self.home / dest, **kw)


@pytest.fixture
def fleet(work, monkeypatch):
    for k, v in {"busy_poll": 0.2, "settle": 0.0, "lost_sleep": 0.1, "other_host_after": 0.5}.items():
        monkeypatch.setitem(jobs.TIMING, k, v)
    home = work.parent / (work.name + "_hosts")
    hosts = {"n1": {"ssh": "user@one", "dir": "jobs", "slots": 2, "procs": 1}, "n2": {"ssh": "user@two", "dir": "jobs", "slots": 1, "procs": 1}}
    return work, home, {"compute": {"backend": "ssh", "hosts": hosts}}


def ssh_cmd(mode=""):
    return f'"{Path(sys.executable).as_posix()}" work.py {mode}'.strip()


def test_ssh_push_run_pull(fleet):
    work, home, cfg = fleet
    (work / "data").mkdir()
    (work / "data" / "in.txt").write_text("input", "utf-8")
    (work / "data" / "__pycache__").mkdir()
    (work / "data" / "__pycache__" / "x.pyc").write_text("no", "utf-8")
    t = FakeSsh(home)
    lines = []
    r = jobs.spread(ssh_cmd(), 5, work, ["out/part_{shard}.json"], project=cfg, push=["work.py", "data"], transport=t, out=lines.append)
    assert r["ok"] and r["done"] == [0, 1, 2, 3, 4] and lines[-1] == "far: end, 5 of 5 parts done"
    assert r["results"] == [f"out/part_{i}.json" for i in range(5)]       # pulled back into the working directory
    used = {l.split()[4] for l in lines if l.startswith("far: part") and " done after " in l}
    assert used == {"n1", "n2"}                                           # both hosts took work
    for dest in ("user@one", "user@two"):
        d = home / dest / "jobs" / r["job"]
        assert (d / "data" / "in.txt").read_text() == "input" and (d / "work.py").exists()
        assert not (d / "data" / "__pycache__").exists() and not (d / ".arkit-jobs").exists()
    assert not (work / "ran").exists()                                    # it ran over there, not here
    assert any(l.startswith("[n1:") and "blas 1" in l for l in lines)
    assert not list((work / ".arkit-jobs" / r["job"]).glob("owed.*.json"))
    rows = jobs.load(work, project=cfg, transport=t)
    assert [x["host"] for x in rows] == ["n1", "n2"] and all(x["answers"] and x["cores"] >= 1 for x in rows)
    assert jobs.clean(work, project=cfg, transport=t, out=lambda l: None)
    assert not (home / "user@one" / "jobs" / r["job"]).exists() and not (work / ".arkit-jobs").exists()
    assert (work / "out/part_4.json").exists()


def test_ssh_host_that_does_not_answer_gets_no_work(fleet):
    work, home, cfg = fleet
    t = FakeSsh(home, down={"user@two"})
    lines = []
    r = jobs.spread(ssh_cmd(), 3, work, ["out/part_{shard}.json"], project=cfg, push=["work.py"], transport=t, out=lines.append)
    assert r["ok"] and all(" on n1 " in l for l in lines if l.startswith("far: part"))
    assert not any("exec " in c for d, c in t.calls if d == "user@two")
    assert (work / ".arkit-jobs" / r["job"] / "owed.n2.json").exists()    # it still lacks the files, on record
    rows = jobs.load(work, project=cfg, transport=t)
    assert rows[0]["answers"] and not rows[1]["answers"]


def test_ssh_lost_link_is_not_the_parts_fault_and_retry_moves_host(fleet, monkeypatch):
    work, home, cfg = fleet
    t = FakeSsh(home, fail_first=["user@one"])
    lines = []
    r = jobs.spread(ssh_cmd(), 2, work, ["out/part_{shard}.json"], project=cfg, push=["work.py"], tries=1, transport=t, out=lines.append)
    assert r["ok"], lines                                                 # tries=1, yet the part lost with the link ran again
    assert any("host unreachable, sent out again" in l for l in lines)

    # a part that fails on one host has its second try on the other one, and is not thrown away
    monkeypatch.setitem(jobs.TIMING, "other_host_after", 60.0)
    shutil.rmtree(work / "out")
    lines = []
    r = jobs.spread(ssh_cmd("notone"), 3, work, ["out/part_{shard}.json"], project=cfg, push=["work.py"], name="moves",
                    transport=FakeSsh(home), out=lines.append)
    assert r["ok"], lines
    parts = [l.split() for l in lines if l.startswith("far: part")]
    assert {(x[4], x[5]) for x in parts} == {("n1", "FAILED"), ("n2", "done")}
    assert any("exit 5" in l and "try 2 of 2 follows" in l for l in lines)


def test_ssh_stale_copy_blocks_the_host(fleet, monkeypatch):
    """A push that cannot be delivered leaves the host without work; nothing runs on an old copy."""
    work, home, cfg = fleet
    only = {"compute": {"backend": "ssh", "hosts": {"n1": cfg["compute"]["hosts"]["n1"]}}}

    class NoPush(FakeSsh):
        def popen(self, dest, remote_cmd, **kw):
            return super().popen(dest, "exit 1" if "tar -xf" in remote_cmd else remote_cmd, **kw)
    t = NoPush(home)
    monkeypatch.setitem(jobs.TIMING, "give_up", 1.0)
    lines = []
    r = jobs.spread(ssh_cmd(), 2, work, ["out/part_{shard}.json"], project=only, push=["work.py"], transport=t, out=lines.append)
    assert not r["ok"] and r["failed"] == [0, 1] and not any("exec " in c for _, c in t.calls)
    assert any("push to n1 failed, it gets no work" in l for l in lines)
    assert lines[-1] == "far: end, 0 of 2 parts done, failed: [0, 1], no host took the rest"


def test_ssh_stop_from_another_thread(fleet):
    """A capability runs the spread through the Python API; stop reaches it, ends the parts here and asks the hosts."""
    work, home, cfg = fleet
    t = FakeSsh(home)
    got, lines = {}, []
    th = threading.Thread(target=lambda: got.update(jobs.spread(ssh_cmd("hang"), 4, work, ["out/part_{shard}.json"], project=cfg,
                                                                push=["work.py"], name="hang", transport=t, out=lines.append)))
    th.start()
    ran = home / "user@one" / "jobs" / "hang" / "ran"
    far = [home / d / "jobs" / "hang" / "ran" / f"{i}.pid" for d in ("user@one", "user@two") for i in (2, 3)]
    t_end = time.time() + 60
    while time.time() < t_end and not (sum(f.exists() for f in far) == 2 and len(list(work.glob("out/part_*.json"))) == 2):
        time.sleep(0.1)
    pids = [int(f.read_text()) for f in far if f.exists()]
    assert len(pids) == 2 and all(jobs.proc_token(x) for x in pids)
    said = []
    jobs.stop(work, project=cfg, transport=t, out=said.append)
    th.join(30)
    assert not th.is_alive() and got["stopped"] and not got["ok"] and got["done"] == [0, 1]
    assert lines[-1] == "far: end, 2 of 4 parts done, stopped"
    assert "n1: " in said[0] and "processes ended" in said[0]              # the hosts were asked to end what runs in the job's directory
    assert sum("processes ended" in c for _, c in t.calls) >= 2
    t_end = time.time() + 10
    while time.time() < t_end and any(jobs.proc_token(x) for x in pids):
        time.sleep(0.1)
    assert not any(jobs.proc_token(x) for x in pids)


def test_ssh_room_and_config_checks(tmp_path):
    class Canned:
        def __init__(self, text, rc=0):
            self.text, self.rc = text, rc

        def popen(self, dest, remote_cmd, **kw):
            return jobs.popen([sys.executable, "-c", f"import sys; sys.stdout.write({self.text!r}); sys.exit({self.rc})"], **kw)
    mk = lambda text, rc=0, **cfg: jobs.SshHost("h", {"slots": 2, **cfg}, tmp_path, "job", Canned(text, rc))
    h = mk("banner line\nL 3.20 2.0 1.0 2/900 77\nN 64\nM 41.5\n")
    assert h.load() == (3, 64, 41.5) and h.room() is True and h.procs_now == 32
    assert mk("L 40.0\nN 64\nM 10\n").room() is False                     # 40 busy + 32 wanted > 64
    assert mk("L 40.0\nN 64\nM 10\n", procs=16).room() is True
    assert mk("L 1.0\nN 64\nM 93\n").room() is False                      # memory above the limit
    assert mk("L 1.0\nN 64\nM\n").room() is True                          # memory unknown does not hold work back
    assert mk("L 30.0\nN 64\nM 10\n", procs=32, headroom=0.85).room() is False
    assert mk("", rc=255).room() is None and mk("garbage").load() is None
    assert mk("L 1\nN 4\nM 1\n", polite=True).force is False
    for bad in ({"dir": "a b"}, {"dir": "x; rm -rf ~"}, {"dir": "../up"}, {"path": 'a"b'}):
        with pytest.raises(ValueError):
            jobs.SshHost("h", bad, tmp_path, "job", None)
