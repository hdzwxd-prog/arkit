"""arkit.agents with a real child process: a fake CLI started through a shim, the way npm installs one.

Covers what parsing tests cannot: prompt bytes on stdin, the working directory, the saved prompt and logs,
timeout with a kill of the whole process tree, resume after that interruption, and the log guards.
"""
import json
import os
import sys
import time
from pathlib import Path

import pytest

from arkit import agents
from arkit.agents import base

FAKE = r'''
import json, os, subprocess, sys, time
a = sys.argv[1:]
kind, mode = os.environ["FAKE_KIND"], os.environ.get("FAKE_MODE", "ok")
data = sys.stdin.buffer.read().decode("utf-8")
with open(os.environ["FAKE_REC"], "a", encoding="utf-8") as fh:
    fh.write(json.dumps({"argv": a, "stdin": data, "cwd": os.getcwd(), "probe": os.environ.get("PROBE", ""),
                         "utf8": os.environ.get("PYTHONUTF8", "")}) + "\n")

def emit(o):
    sys.stdout.buffer.write((json.dumps(o, ensure_ascii=False) + "\n").encode("utf-8"))
    sys.stdout.flush()

def hang():
    beat = "import sys,time\nwhile True:\n open(sys.argv[1],'a').write('x'); time.sleep(0.1)\n"
    subprocess.Popen([sys.executable, "-c", beat, os.environ["FAKE_BEAT"]], stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(600)

if kind == "claude":
    resumed = a[a.index("--resume") + 1] if "--resume" in a else None
    sid = resumed or "sess-1"
    print("Exit route verified")                      # wrappers print banners into the stream
    emit({"type": "system", "subtype": "init", "session_id": sid, "model": "fake-model"})
    emit({"type": "assistant", "message": {"model": "fake-model", "content": [{"type": "text", "text": "working"}]}})
    if mode == "hang" and not resumed:
        hang()
    if mode == "flood":
        while True:
            sys.stdout.write("x" * 4096 + "\n"); sys.stdout.flush()
    open("made.txt", "w", encoding="utf-8").write("arkit-ok")
    text = ("resumed " + resumed + ": " if resumed else "") + data.splitlines()[0]
    emit({"type": "result", "subtype": "success", "is_error": False, "result": text, "session_id": sid,
          "total_cost_usd": 0.01, "permission_denials": [],
          "usage": {"input_tokens": 7, "cache_creation_input_tokens": 2, "cache_read_input_tokens": 3, "output_tokens": 5}})
elif kind == "codex":
    last = a[a.index("-o") + 1]
    resumed = a[a.index("resume") + 1] if "resume" in a else None
    tid = resumed or "thread-1"
    sys.stderr.write("WARNING: failed to clean up stale arg0 temp dirs: x (os error 145)\n")
    emit({"type": "thread.started", "thread_id": tid})
    emit({"type": "turn.started"})
    if mode == "hang" and not resumed:
        hang()
    text = ("resumed: " if resumed else "") + data.splitlines()[0]
    emit({"type": "item.completed", "item": {"id": "item_0", "type": "agent_message", "text": text}})
    open(last, "w", encoding="utf-8-sig").write(text)
    n = 3 if resumed else 1
    emit({"type": "turn.completed", "usage": {"input_tokens": 1000 * n, "cached_input_tokens": 400 * n,
                                              "cache_write_input_tokens": 0, "output_tokens": 10 * n}})
elif kind == "agy":
    pointer = a[a.index("-p") + 1]
    path = pointer[len("Read the UTF-8 file "):pointer.index(" and carry out")]
    task = open(path, encoding="utf-8").read()
    cid = a[a.index("--conversation") + 1] if "--conversation" in a else "conv-1"
    emit({"event": "init", "conversation_id": cid})
    emit({"event": "result", "result": {"conversation_id": cid, "status": "SUCCESS", "response": task.splitlines()[0],
                                        "error": "", "usage": {"input_tokens": 30, "output_tokens": 4,
                                                               "thinking_tokens": 0, "cache_read_tokens": 10,
                                                               "total_tokens": 34}}})
    assert data == ""
sys.exit(int(os.environ.get("FAKE_RC", "0")))
'''


@pytest.fixture
def fake(tmp_path, monkeypatch):
    """A shim in front of the fake CLI: .cmd on Windows, a shell script elsewhere."""
    script = tmp_path / "fake_cli.py"
    script.write_text(FAKE, encoding="utf-8")
    if os.name == "nt":
        shim = tmp_path / "fake.cmd"
        shim.write_text(f'@echo off\r\n"{sys.executable}" "{script}" %*\r\nexit /b %errorlevel%\r\n', encoding="ascii")
    else:
        shim = tmp_path / "fake"
        shim.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n', encoding="ascii")
        shim.chmod(0o755)
    monkeypatch.setenv("FAKE_REC", str(tmp_path / "rec.jsonl"))
    monkeypatch.setenv("FAKE_BEAT", str(tmp_path / "beat.txt"))
    monkeypatch.setattr(base, "POLL_S", 0.2)

    def profile(cli, **kw):
        monkeypatch.setenv("FAKE_KIND", cli)
        return {"cli": cli, "bin": str(shim), "name": f"fake-{cli}", "max_parallel": 2,
                "tiers": {"standard": {"model": "std-model", "effort": "medium"}}, **kw}
    profile.records = lambda: [json.loads(x) for x in (tmp_path / "rec.jsonl").read_text(encoding="utf-8").splitlines()]
    profile.beat = tmp_path / "beat.txt"
    return profile


PROMPT = "读 TASK.md 并完成任务 — “引号” & <angle> %PATH%\nsecond line\n"


def test_claude_turn_through_a_shim(fake, tmp_path):
    wd = tmp_path / "work dir"
    (wd / "fig").mkdir(parents=True)
    (wd / "fig" / "a.png").write_bytes(b"png")
    r = agents.run_agent(fake("claude"), wd, PROMPT, name="s1.solve", access="full", images=["fig/a.png"],
                         env={"PROBE": "42"}, log_dir=tmp_path / "logs")
    assert r["status"] == "ok", r
    assert r["text"].startswith("读 TASK.md 并完成任务 — “引号” & <angle> %PATH%")
    assert r["session"] == "sess-1" and r["cli"] == "claude" and r["model"] == "fake-model" and r["reached_model"]
    assert r["usage"] == {"input": 7, "cache_create": 2, "cache_read": 3, "output": 5, "cost_usd": 0.01}
    assert r["returncode"] == 0 and r["seconds"] > 0
    rec = fake.records()[0]
    # the prompt went in as UTF-8 bytes on stdin, not through the shell; the image note names the relative path
    assert rec["stdin"] == PROMPT + base.IMAGES_NOTE + "fig/a.png"
    assert Path(rec["cwd"]).resolve() == wd.resolve() and rec["probe"] == "42" and rec["utf8"] == "1"
    assert rec["argv"] == ["-p", "--output-format", "stream-json", "--verbose", "--permission-mode", "bypassPermissions",
                           "--model", "std-model", "--effort", "medium"]
    assert (tmp_path / "logs" / "s1.solve.prompt.md").read_bytes() == rec["stdin"].encode("utf-8")
    assert Path(r["log"]) == (tmp_path / "logs" / "s1.solve.events.jsonl").resolve()
    assert "Exit route verified" in Path(r["log"]).read_text(encoding="utf-8")
    assert (wd / "made.txt").read_text(encoding="utf-8") == "arkit-ok"   # the agent worked in the workdir


def test_timeout_kills_the_tree_and_the_session_can_be_resumed(fake, tmp_path, monkeypatch):
    prof = fake("claude")
    monkeypatch.setenv("FAKE_MODE", "hang")
    t0 = time.time()
    r1 = agents.run_agent(prof, tmp_path / "w", "long task", name="k", timeout_s=3, log_dir=tmp_path / "logs")
    assert r1["status"] == "timeout" and "timeout after 3 s" in r1["detail"] and time.time() - t0 < 60
    assert r1["session"] == "sess-1" and r1["reached_model"] and r1["text"] == "working"
    time.sleep(1.0)                      # the grandchild the agent started must be dead too
    n = fake.beat.stat().st_size
    assert n > 0
    time.sleep(1.0)
    assert fake.beat.stat().st_size == n
    # resume after the interruption: same session, the turn completes
    r2 = agents.run_agent(prof, tmp_path / "w", "continue from the files on disk", name="k", timeout_s=60,
                          session=r1["session"], log_dir=tmp_path / "logs")
    assert r2["status"] == "ok" and r2["text"] == "resumed sess-1: continue from the files on disk"
    assert fake.records()[-1]["argv"][-2:] == ["--resume", "sess-1"]
    assert (tmp_path / "logs" / "k.events.jsonl.prev1").is_file()   # the cut turn's stream is kept


def test_stall_and_log_guards(fake, tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "hang")
    r = agents.run_agent(fake("claude", stall_s=1), tmp_path / "w", "x", name="stall", timeout_s=120)
    assert r["status"] == "killed" and "stalled" in r["detail"]
    monkeypatch.setenv("FAKE_MODE", "flood")
    monkeypatch.setattr(base, "LOG_MAX_BYTES", 200_000)
    r = agents.run_agent(fake("claude"), tmp_path / "w", "x", name="flood", timeout_s=120)
    assert r["status"] == "error" and "event log over" in r["detail"]


def test_codex_turn_and_resume_with_per_turn_usage(fake, tmp_path):
    prof, logs = fake("codex"), tmp_path / "logs"
    r1 = agents.run_agent(prof, tmp_path / "w", "first 任务\nmore", name="a.t1", tier="cheap", access="write", log_dir=logs)
    assert r1["status"] == "ok" and r1["text"] == "first 任务" and r1["session"] == "thread-1"
    assert r1["usage"] == {"input": 600, "cache_create": 0, "cache_read": 400, "output": 10, "cost_usd": None}
    assert r1["model"] == "std-model"      # the tier fell back to standard; codex does not echo the model
    argv = fake.records()[0]["argv"]
    assert argv[:5] == ["exec", "--json", "--skip-git-repo-check", "--color", "never"] and argv[-1] == "-"
    assert argv[argv.index("-C") + 1] == str((tmp_path / "w").resolve()) and "workspace-write" in argv
    r2 = agents.run_agent(prof, tmp_path / "w", "second", name="a.t2", access="write", session=r1["session"], log_dir=logs)
    assert r2["status"] == "ok" and r2["text"] == "resumed: second" and r2["session"] == "thread-1"
    # the stream reports thread totals (3000/1200/30); the first turn's log is subtracted
    assert r2["usage"] == {"input": 1200, "cache_create": 0, "cache_read": 800, "output": 20, "cost_usd": None}
    argv = fake.records()[1]["argv"]
    assert argv[argv.index("resume") - 2] == "-o" and argv[-3:] == ["resume", "thread-1", "-"]


def test_codex_cut_before_the_turn_completes(fake, tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "hang")
    r = agents.run_agent(fake("codex"), tmp_path / "w", "x", name="c", timeout_s=2)
    assert r["status"] == "timeout" and r["session"] == "thread-1"


def test_agy_gets_a_pointer_to_the_prompt_file(fake, tmp_path):
    r = agents.run_agent(fake("agy"), tmp_path / "w", PROMPT, name="judge", access="read", timeout_s=120)
    assert r["status"] == "ok" and r["text"] == PROMPT.splitlines()[0] and r["session"] == "conv-1"
    assert r["usage"] == {"input": 20, "cache_create": 0, "cache_read": 10, "output": 4, "cost_usd": None}
    argv = fake.records()[0]["argv"]
    pfile = (tmp_path / "w" / ".arkit" / "logs" / "judge.prompt.md").resolve()
    assert argv[-1] == f"Read the UTF-8 file {pfile.as_posix()} and carry out the task in it."
    assert argv[argv.index("--mode") + 1] == "plan" and "--print-timeout" in argv


def test_nonzero_exit_without_output_is_no_session(fake, tmp_path, monkeypatch):
    prof = fake("none")            # the fake prints nothing for an unknown kind
    prof["cli"] = "claude"
    monkeypatch.setenv("FAKE_RC", "3")
    r = agents.run_agent(prof, tmp_path / "w", "x", name="n")
    assert r["status"] == "no_session" and r["returncode"] == 3 and not r["reached_model"] and r["session"] is None


@pytest.mark.skipif(os.name != "nt", reason="cmd.exe shims exist only on Windows")
def test_shim_refuses_arguments_cmd_would_reinterpret(fake, tmp_path):
    prof = fake("claude", tiers={"standard": {"model": "a&b", "effort": ""}})
    r = agents.run_agent(prof, tmp_path / "w", "x", name="n")
    assert r["status"] == "error" and "shim" in r["detail"]
    assert not (tmp_path / "rec.jsonl").exists()   # nothing was started


def test_selftest_through_a_process(fake, tmp_path):
    r = agents.selftest(fake("claude"), timeout_s=60)
    assert r["status"] == "error" and "unexpected reply" in r["detail"]   # the fake echoes the prompt, not the JSON
    assert fake.records()[0]["argv"][4:8] == ["--permission-mode", "dontAsk", "--tools", "Read,Glob,Grep"]


# ---------------------------------------------------------------- probes (--version, login status)
SLOW = '''import subprocess, sys, time
from pathlib import Path
# a launcher whose child inherits stdout and outlives it: the case that used to hold a probe for 40 s
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(40)"])
Path(sys.argv[1]).write_text(str(child.pid), encoding="ascii")
print("slowcli 1.2.3", flush=True)
time.sleep(40)
'''


def _alive(pid: int) -> bool:
    if os.name == "nt":
        import ctypes
        h = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code = ctypes.c_ulong()
        ctypes.windll.kernel32.GetExitCodeProcess(h, ctypes.byref(code))
        ctypes.windll.kernel32.CloseHandle(h)
        return code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    try:  # a killed child of a killed parent stays a zombie until init reaps it
        return Path(f"/proc/{pid}/stat").read_text().split(") ")[-1][0] != "Z"
    except OSError:
        return True


@pytest.fixture
def slow(tmp_path):
    """A CLI that never answers, behind a shim (.cmd on Windows) and with a grandchild holding stdout."""
    script, pidf = tmp_path / "slow_cli.py", tmp_path / "child.pid"
    script.write_text(SLOW, encoding="utf-8")
    if os.name == "nt":
        shim = tmp_path / "slow.cmd"
        shim.write_text(f'@echo off\r\n"{sys.executable}" "{script}" "{pidf}" %*\r\n', encoding="ascii")
    else:
        shim = tmp_path / "slow"
        shim.write_text(f'#!/bin/sh\n"{sys.executable}" "{script}" "{pidf}" "$@"\n', encoding="ascii")
        shim.chmod(0o755)
    return str(shim), pidf


def _gone(pidf: Path, within: float = 10) -> bool:
    end = time.time() + within
    while time.time() < end:
        if pidf.is_file() and pidf.read_text() and not _alive(int(pidf.read_text())):
            return True
        time.sleep(0.2)
    return False


def test_run_quick_keeps_its_timeout_when_a_grandchild_holds_the_output(slow):
    shim, pidf = slow
    t0 = time.time()
    rc, out, err = base.run_quick([shim, "--version"], timeout=3)
    took = time.time() - t0
    assert took < 15, f"run_quick(timeout=3) came back after {took:.1f} s"
    assert rc is None and "TimeoutExpired" in err and "3 s" in err
    assert "slowcli 1.2.3" in out          # what the CLI did print is kept
    assert _gone(pidf), "the grandchild of the timed-out probe is still running"


def test_run_quick_normal_calls_and_missing_binary(tmp_path):
    rc, out, err = base.run_quick([sys.executable, "-c", "import sys; print('v 1.0'); print('warn', file=sys.stderr); sys.exit(3)"])
    assert (rc, out.strip(), err.strip()) == (3, "v 1.0", "warn")
    rc, out, err = base.run_quick([str(tmp_path / "no-such-cli"), "--version"])
    assert rc is None and out == "" and err


def test_detect_is_bounded_by_one_timeout_not_the_sum(slow, monkeypatch):
    """Three CLIs that never answer, two probe calls each: detect() waits for the slowest call only."""
    shim, pidf = slow
    quick = base.run_quick
    monkeypatch.setattr(base, "run_quick", lambda argv, timeout=30, env=None: quick(argv, timeout=3, env=env))
    for cli in ("CLAUDE_BIN", "CODEX_BIN", "AGY_BIN"):
        monkeypatch.setenv(cli, shim)
    t0 = time.time()
    d = agents.detect()
    took = time.time() - t0
    assert took < 15, f"detect() took {took:.1f} s for 3 s probes"
    for cli in ("claude", "codex", "agy"):
        assert d[cli]["found"] and d[cli]["path"] == shim and d[cli]["logged_in"] is None
        assert "no answer in 3 s" in d[cli]["note"], d[cli]
    assert d["codex"]["version"] == ""     # the fake prints no codex-cli line
    assert _gone(pidf)
