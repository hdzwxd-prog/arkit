import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from arkit import config, util

PY = sys.executable


def test_jsave_jload_roundtrip_and_backup(tmp_path):
    f = tmp_path / "a" / "state.json"
    util.jsave(f, {"k": "中文", "n": 1}, backup=True)
    util.jsave(f, {"k": "v2"}, backup=True)
    assert util.jload(f) == {"k": "v2"}
    assert [p.name for p in f.parent.iterdir() if ".tmp" in p.name] == []      # no temporary file left behind
    f.write_text("{broken", encoding="utf-8")
    assert util.jload(f, "dflt") == "dflt"
    assert util.jload(f, backup=True) == {"k": "中文", "n": 1}                  # falls back to the rolling backup
    with pytest.raises(ValueError):
        util.jload(f, strict=True)
    assert util.jload(tmp_path / "none.json", 7, strict=True) == 7


def test_jsave_threads_never_show_a_torn_file(tmp_path):
    f, stop, bad = tmp_path / "s.json", threading.Event(), []

    def writer(i):
        for k in range(60):
            util.jsave(f, {"who": i, "pad": "x" * 2000, "k": k})

    def reader():
        while not stop.is_set():
            v = util.jload(f, {"pad": "x" * 2000})
            if len(v["pad"]) != 2000:
                bad.append(v)

    r = threading.Thread(target=reader)
    r.start()
    ws = [threading.Thread(target=writer, args=(i,)) for i in range(4)]
    [w.start() for w in ws]
    [w.join() for w in ws]
    stop.set()
    r.join()
    assert not bad and util.jload(f)["k"] == 59


def test_jappend_from_threads(tmp_path):
    f = tmp_path / "u.jsonl"
    ts = [threading.Thread(target=lambda i=i: [util.jappend(f, {"i": i, "j": j}) for j in range(25)])
          for i in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    rows = util.jlines(f)
    assert len(rows) == 200 and {(r["i"], r["j"]) for r in rows} == {(i, j) for i in range(8) for j in range(25)}
    with open(f, "ab") as h:
        h.write(b'{"cut": ')                                                    # a cut last line is skipped
    assert len(util.jlines(f)) == 200


def test_text_helpers(tmp_path):
    assert util.sha256_text("abc") == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    (tmp_path / "f.bin").write_bytes(b"abc")
    assert util.sha256(tmp_path / "f.bin") == util.sha256_text("abc")
    assert util.sha256_tree(tmp_path) == {"f.bin": util.sha256_text("abc")}
    assert util.last_json_object('x {"a": 1} then {"b": {"c": [1, {"d": 2}]}} end {oops') == {"b": {"c": [1, {"d": 2}]}}
    assert util.last_json_object("no json here") is None
    assert util.safe_name("a b/c:d") == "a_b_c_d" and len(util.safe_name("x" * 300)) == 80
    assert util.safe_name("x" * 300) != util.safe_name("x" * 299 + "y")
    assert util.eff_tokens({"input": 10, "cache_create": 5, "cache_read": 100, "output": 3}) == 28
    (tmp_path / "log.txt").write_text("\n".join(f"l{i}" for i in range(50)), encoding="utf-8")
    assert util.tail(tmp_path / "log.txt", 2) == ["l48", "l49"] and util.tail(tmp_path / "nope") == []
    assert util.rel(tmp_path / "a" / "b", tmp_path) == "a/b"


def test_file_lock_threads_and_processes(tmp_path):
    f = tmp_path / "x.lock"
    a, b = util.FileLock(f), util.FileLock(f)
    assert a.acquire(blocking=False) and not b.acquire(blocking=False)
    a.release()
    assert b.acquire(blocking=False)
    b.release()
    with pytest.raises(TimeoutError):
        with util.FileLock(f):
            util.FileLock(f, timeout=0.2).acquire()
    # another process holds it; the lock goes away when that process dies
    code = ("import sys, time; sys.path.insert(0, sys.argv[2]); from arkit import util\n"
            "l = util.FileLock(sys.argv[1]); l.acquire(); open(sys.argv[1] + '.held', 'w').close(); time.sleep(60)")
    src = str(Path(util.__file__).resolve().parents[1])
    p = subprocess.Popen([PY, "-c", code, str(f), src], creationflags=util.NO_WINDOW)
    try:
        t0 = time.time()
        while not os.path.exists(str(f) + ".held") and time.time() - t0 < 30:
            time.sleep(0.05)
        assert os.path.exists(str(f) + ".held")
        assert not util.FileLock(f).acquire(blocking=False)
    finally:
        util.kill_tree(p.pid)
        p.wait(10)
    lk = util.FileLock(f, timeout=10)
    assert lk.acquire()
    lk.release()


def test_process_identity_and_kill_tree(tmp_path):
    # parent starts a child; kill_tree on the parent must take the child with it
    code = ("import subprocess, sys, time\n"
            "c = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
            "open(sys.argv[1], 'w').write(str(c.pid)); time.sleep(60)")
    p = subprocess.Popen([PY, "-c", code, str(tmp_path / "child.pid")], creationflags=util.NO_WINDOW)
    try:
        t0 = time.time()
        while not (tmp_path / "child.pid").exists() or not (tmp_path / "child.pid").read_text():
            assert time.time() - t0 < 30
            time.sleep(0.05)
        child = int((tmp_path / "child.pid").read_text())
        start = util.proc_start(p.pid)
        assert start and util.pid_alive(p.pid, start) and util.pid_alive(child)
        assert not util.pid_alive(p.pid, "some other start time")       # same pid number, different process
        assert child in util.proc_tree(p.pid)
        killed = util.kill_tree(p.pid)
        assert p.pid in killed and child in killed
    finally:
        p.kill()
        p.wait(10)
    t0 = time.time()
    while util.pid_alive(child) and time.time() - t0 < 10:
        time.sleep(0.1)
    assert not util.pid_alive(p.pid) and not util.pid_alive(child)
    assert util.proc_start(None) is None and util.kill_tree(None) == []


def test_run_command(tmp_path):
    rc, out = util.run([PY, "-c", "import sys; print('héllo 中'); sys.stderr.write('err'); sys.exit(3)"],
                       cwd=tmp_path, env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    assert rc == 3 and "héllo 中" in out and "err" in out
    rc, out = util.run([PY, "-c", "import sys; print(sys.stdin.read().upper())"], input="abc")
    assert rc == 0 and "ABC" in out
    t0 = time.time()
    with pytest.raises(TimeoutError):
        util.run([PY, "-c", "import time; print('x', flush=True); time.sleep(60)"], timeout=1.5)
    assert time.time() - t0 < 30


def test_config_defaults_and_merge(tmp_path):
    cfg = config.load(tmp_path)
    assert cfg["project"] == {"name": tmp_path.name, "language": "zh"} and cfg["roles"]["default"] == "claude"
    assert cfg["access"]["max"] == "full" and cfg["budget"]["tokens_max"] == 0
    (tmp_path / "arkit.toml").write_text('''
[project]
name = "demo"
language = "en"
[agents.fast]
cli = "codex"
max_parallel = 5
[agents.fast.tiers]
strong = { model = "", effort = "high" }
[roles]
default = "fast"
"write.reviewer" = "mock"
[access]
max = "write"
[env]
openalex_mailto = "ARKIT_TEST_MAILTO"
''', encoding="utf-8")
    sub = tmp_path / "a" / "b"
    sub.mkdir(parents=True)
    assert config.find_project(sub) == tmp_path.resolve()
    pr = config.Project(config.find_project(sub))
    assert (pr.name, pr.language, pr.domain, pr.state) == ("demo", "en", pr.root / "domain", pr.root / ".arkit")
    assert pr.config["compute"]["backend"] == "local"                       # defaults stay under what the file gives
    fast = pr.role_profile("solve", "route")
    assert fast["name"] == "fast" and fast["cli"] == "codex" and fast["max_parallel"] == 5
    assert fast["tiers"]["strong"]["effort"] == "high" and fast["bin"] == ""
    assert pr.role_profile("write", "reviewer")["cli"] == "mock"            # built-in profile, not declared
    assert pr.role_profile("write", "reviewer", "fast")["name"] == "fast"
    with pytest.raises(KeyError):
        pr.profile("nobody")
    os.environ["ARKIT_TEST_MAILTO"] = "x@example.org"
    try:
        assert pr.env("openalex_mailto") == "x@example.org" and pr.env("unknown", "d") == "d"
    finally:
        del os.environ["ARKIT_TEST_MAILTO"]
    assert config.min_access("full", "write") == "write" and config.min_access(None, "read", "full") == "read"


def test_config_errors(tmp_path):
    with pytest.raises(FileNotFoundError):
        config.find_project(tmp_path)
    (tmp_path / "arkit.toml").write_text("[access]\nmax = 'root'\n", encoding="utf-8")
    with pytest.raises(ValueError):
        config.load(tmp_path)
    (tmp_path / "arkit.toml").write_text("not = toml = at all", encoding="utf-8")
    with pytest.raises(ValueError):
        config.load(tmp_path)
    assert config.Project(tmp_path, {"project": {"language": "en"}}).language == "en"


def test_caps_helpers(tmp_path):
    from arkit import caps
    assert caps.render("You write for {{JOURNAL_NAME}}; run {{PY}} tools. \\textbf{{x}} {{a}}",
                       {"JOURNAL_NAME": "J", "PY": "python", "UNUSED": 1}) \
        == "You write for J; run python tools. \\textbf{{x}} {{a}}"
    with pytest.raises(ValueError, match=r"\{\{PY\}\}"):
        caps.render("{{JOURNAL}} {{PY}}", {"JOURNAL": "J"})
    assert caps.slots("{{A}} {{B}} {{A}}") == ["A", "B"]
    files = caps.write_instructions(tmp_path / "wd", "rules\n中文")
    assert [f.name for f in files] == ["CLAUDE.md", "AGENTS.md", "GEMINI.md"]
    assert {f.read_bytes() for f in files} == {"rules\n中文\n".encode("utf-8")}
    d = tmp_path / "morecaps" / "zz_util_cap"
    d.mkdir(parents=True)
    (d / "card.json").write_text(json.dumps({"title_en": "t"}), encoding="utf-8")
    (d / "cap.py").write_text("def run(run):\n    return {'ok': 1}\n", encoding="utf-8")
    (d / "note.md").write_text("hi", encoding="utf-8")
    caps.add_path(d.parent)
    try:
        assert caps.discover()["zz_util_cap"] == {"title_en": "t", "id": "zz_util_cap"}
        assert caps.load("zz_util_cap").run(None) == {"ok": 1} and caps.text("zz_util_cap", "note.md") == "hi"
        with pytest.raises(KeyError):
            caps.load("zz_no_such_cap")
    finally:
        caps.__path__.remove(str(d.parent.resolve()))
        [sys.modules.pop(m) for m in list(sys.modules) if "zz_util_cap" in m]


def test_artifacts_registry(tmp_path):
    from arkit import artifacts
    artifacts.register("zz_kind", lambda p, project=None: [] if (p / "ok").exists() else ["缺 ok"], "测试类型")
    try:
        assert artifacts.kinds()["zz_kind"] == "测试类型"
        assert artifacts.check("zz_kind", tmp_path) == ["缺 ok"]
        (tmp_path / "ok").write_text("")
        assert artifacts.check("zz_kind", tmp_path) == []
        assert "路径不存在" in artifacts.check("zz_kind", tmp_path / "nope")[0]
        assert "未知的产物类型" in artifacts.check("zz_no_kind", tmp_path)[0]
        artifacts.register("zz_boom", lambda p, project=None: 1 / 0)
        assert "ZeroDivisionError" in artifacts.check("zz_boom", tmp_path)[0]
    finally:
        artifacts.unregister("zz_kind")
        artifacts.unregister("zz_boom")


def test_scrub_and_writes_survive_lone_surrogates(tmp_path):
    import json
    bad = json.loads('{"a\\ud83d": ["x\\ud83d", {"b": "\\udc00 y"}], "ok": "\\ud83d\\ude00", "n": 1}')
    clean = util.scrub(bad)
    assert clean == {"a\ufffd": ["x\ufffd", {"b": "\ufffd y"}], "ok": "\U0001f600", "n": 1}
    assert util.scrub("plain") == "plain" and util.utf8("é\ud83d") == "é\ufffd".encode("utf-8")
    util.jsave(tmp_path / "s.json", bad)
    assert util.jload(tmp_path / "s.json") == clean
    util.write_text(tmp_path / "t.txt", "a\ud83d")
    assert util.read_text(tmp_path / "t.txt") == "a\ufffd"
    util.jappend(tmp_path / "u.jsonl", {"t": "\udfff"})
    assert util.jlines(tmp_path / "u.jsonl") == [{"t": "\ufffd"}]
    assert util.last_json_object('x {"k": "\\ud83d"}') == {"k": "\ufffd"}
    util.log("line \ud83d", tmp_path / "l.log")
    assert len(util.sha256_text("\ud83d")) == 64


def test_sweep_tmp_removes_only_stale_files_of_atomic_writes(tmp_path):
    import os
    import shutil
    import subprocess
    import sys
    import time
    d = tmp_path / "pkg" / "eval"
    d.mkdir(parents=True)
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    dead = d / f"HASHES.json.tmp{p.pid}_7"                    # its writer is gone
    mine = d / f"score.py.tmp{os.getpid()}_7"                 # this process may be writing it right now
    old = d / f"old.json.tmp{os.getpid()}_8"                  # ... but not for an hour
    other = [d / "data.tmp", d / "x.tmp12_", d / "tmp1_2.json", d / "real.json"]
    for f in (dead, mine, old, *other):
        f.write_text("x", encoding="utf-8")
    os.utime(old, (time.time() - 3600,) * 2)
    assert util.is_tmp_name(dead.name) and not any(util.is_tmp_name(f.name) for f in other)
    assert set(util.sha256_tree(tmp_path / "pkg")) == {"eval/" + f.name for f in other}
    shutil.copytree(tmp_path / "pkg", tmp_path / "copy", ignore=util.ignore_tmp)
    assert sorted(f.name for f in (tmp_path / "copy/eval").iterdir()) == sorted(f.name for f in other)
    removed = util.sweep_tmp(tmp_path / "pkg")
    assert sorted(removed) == sorted([str(dead), str(old)]) and mine.exists() and all(f.exists() for f in other)
    assert util.sweep_tmp(tmp_path / "missing") == []
