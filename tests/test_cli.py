"""The command line, through real subprocesses: init, caps, plan check / approve, run in the background with the
mock CLI, a gate answered with `decide`, resume after the worker was killed in the middle, refusal of a changed plan.

The capability used is a fake one made here and found through ARKIT_CAPS_PATH, so the test does not depend on
which real capabilities are installed.
"""
import json
import os
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

SRC = str(Path(__file__).resolve().parents[1] / "src")
for _m in ("arkit.util", "arkit.config", "arkit.agents", "arkit.artifacts", "arkit.caps", "arkit.engine"):
    pytest.importorskip(_m)

CARD = {
    "id": "alpha", "title_zh": "测试能力", "title_en": "Test capability",
    "does_zh": ["把一张卡片改写成另一张"], "cannot_zh": ["不做任何科研"],
    "inputs": [{"name": "card", "kind": "card", "required": True, "desc_zh": "输入卡片"}],
    "outputs": [{"name": "out", "kind": "card", "path": "cards/{name}.json", "desc_zh": "输出卡片"}],
    "params": [{"name": "name", "type": "str", "desc_zh": "输出卡片的 id"},
               {"name": "ask", "type": "bool", "default": False, "desc_zh": "是否设关口"},
               {"name": "sleep", "type": "float", "default": 0, "desc_zh": "慢步骤睡多久"}],
    "preconditions_zh": [], "gates": [{"id": "confirm", "what_zh": "是否继续", "when_zh": "准备完成后"}],
    "roles": [{"role": "worker", "tier": "cheap", "access": "write", "what_zh": "写卡片标题"}],
    "cost": {"tokens": [1000, 2000], "hours": [0.01, 0.02], "basis_zh": "测试", "scales_with_zh": "无"},
    "needs": {"python_extras": [], "tools": [], "network": False, "agent_access": "write"}, "resumable": True}

CAP_PY = '''
import json, time


def check(project, inputs, params):
    return ["name 不能是 forbidden"] if params.get("name") == "forbidden" else []


def run(run):
    def prep():
        with open(run.dir / "prep.count", "a", encoding="utf-8") as f:
            f.write("x\\n")
        return {"n": 1}
    run.step("prep", prep)
    choice = "go"
    if run.params.get("ask"):
        choice = run.gate("confirm", title="确认继续", question="准备好了，继续吗？", options=["go", "stop"],
                          files=["cards"], detail="测试关口")

    def slow():
        (run.dir / "slow.started").write_text("1", encoding="utf-8")
        time.sleep(float(run.params.get("sleep") or 0))
        return True
    run.step("slow", slow)
    reply = run.agent("title", "worker", "Write a title for the card.", workdir=run.dir / "work",
                      schema={"type": "object", "properties": {"title": {"type": "string"}}, "required": ["title"]})
    src = json.loads(run.inputs["card"].read_text(encoding="utf-8"))
    out = run.outputs["out"]
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"card_id": out.stem, "title": reply["title"],
                               "core": src["core"] + " / " + choice}, ensure_ascii=False), encoding="utf-8")
    run.note(phase="written")
    return {"choice": choice}
'''

MOCK_PY = '''
import json
from pathlib import Path


def respond(call):
    reply = {"title": "title from the mock agent"}
    if call.get("reply_path"):
        p = Path(call["reply_path"])
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(reply), encoding="utf-8")
    return json.dumps(reply)
'''


@pytest.fixture
def env(tmp_path):
    caps = tmp_path / "caps"
    (caps / "alpha").mkdir(parents=True)
    (caps / "alpha" / "card.json").write_text(json.dumps(CARD, ensure_ascii=False), "utf-8")
    (caps / "alpha" / "cap.py").write_text(CAP_PY, "utf-8")
    (caps / "alpha" / "mock.py").write_text(MOCK_PY, "utf-8")
    e = dict(os.environ, PYTHONPATH=SRC, PYTHONUTF8="1", ARKIT_CAPS_PATH=str(caps))
    e.pop("ARKIT_LAUNCH", None)
    return e


def arkit(env, cwd, *args, timeout=120):
    r = subprocess.run([sys.executable, "-m", "arkit", *args], cwd=cwd, env=env, capture_output=True,
                       timeout=timeout, stdin=subprocess.DEVNULL)
    return r.returncode, r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")


def jarkit(env, cwd, *args):
    rc, out, err = arkit(env, cwd, *args, "--json")
    assert out.strip(), f"{args}: rc={rc} stderr={err}"
    return rc, json.loads(out)


@pytest.fixture
def proj(tmp_path, env):
    root = tmp_path / "demo"
    rc, out, err = arkit(env, tmp_path, "init", str(root), "--agent", "mock")
    assert rc == 0, err
    (root / "cards" / "c1.json").write_text(
        json.dumps({"card_id": "c1", "title": "一个问题", "core": "能不能更快"}, ensure_ascii=False), "utf-8")
    return root


def plan(root, pid="p1", **first):
    p = {"plan_id": pid, "goal_zh": "把卡片改写两遍",
         "steps": [{"id": "s1", "cap": "alpha", "inputs": {"card": {"path": "cards/c1.json"}},
                    "params": {"name": "a1", **first}},
                   {"id": "s2", "cap": "alpha", "inputs": {"card": {"from": "s1.out"}}, "params": {"name": "a2"}}],
         "budget": {"tokens_max": 1000000}, "auto_gates": []}
    (root / "plans" / f"{pid}.json").write_text(json.dumps(p, ensure_ascii=False), "utf-8")
    return p


def wait_for(env, root, pid, want, timeout=90):
    """Poll `arkit status` until the plan has one of the wanted states and its worker is gone."""
    t0 = time.monotonic()
    st = {}
    while time.monotonic() - t0 < timeout:
        _, st = jarkit(env, root, "status", pid)
        if st["status"] in want and not st["worker"]["alive"]:
            return st
        time.sleep(0.3)
    raise AssertionError(f"plan {pid} did not reach {want}: {json.dumps(st, ensure_ascii=False)[:2000]}")


# ------------------------------------------------------------------------------------------- smoke

def test_help_lists_commands_and_hides_the_worker(env, tmp_path):
    rc, out, _ = arkit(env, tmp_path, "--help")
    assert rc == 0
    for cmd in ("doctor", "init", "caps", "kinds", "check", "plan", "run", "status", "next", "decide", "stop", "usage"):
        assert cmd in out
    assert "_worker" not in out
    rc, out, _ = arkit(env, tmp_path, "--version")
    assert rc == 0 and out.startswith("arkit ")
    assert arkit(env, tmp_path)[0] == 2


def test_commands_outside_a_project_say_what_to_do(env, tmp_path):
    rc, out, err = arkit(env, tmp_path, "status")
    assert rc == 2 and "arkit init" in err


def test_init_lays_out_the_project(env, proj):
    guide = (proj / "AGENTS.md").read_text("utf-8")
    assert guide == (proj / "CLAUDE.md").read_text("utf-8") == (proj / "GEMINI.md").read_text("utf-8")
    assert "{{" not in guide and "-m arkit" in guide and "never do the science yourself" in guide
    # the PATH-independent call is spelled out, in the form that survives bash as well as cmd and PowerShell
    prefix = next(line for line in guide.splitlines() if line.endswith("-m arkit"))
    assert "\\" not in prefix and Path(sys.executable).as_posix() in prefix
    r = subprocess.run([*shlex.split(prefix), "--version"], capture_output=True, env=env, timeout=60)
    assert r.returncode == 0 and r.stdout.decode().startswith("arkit ")
    assert "bash, cmd and PowerShell" in guide
    for rel in ("arkit.toml", "notes/brief.md", "domain/domain.md", "domain/journals.json", ".gitignore",
                "domain/exemplars/README.md"):
        assert (proj / rel).is_file(), rel
    for rel in ("plans", "cards", "library", "problems", "runs", "papers", "repro", ".arkit"):
        assert (proj / rel).is_dir(), rel
    import tomllib
    cfg = tomllib.loads((proj / "arkit.toml").read_text("utf-8"))
    assert cfg["roles"]["default"] == "mock" and cfg["project"]["name"] == "demo"
    assert {"claude", "codex", "agy", "mock"} <= set(cfg["agents"])
    assert isinstance(json.loads((proj / "domain" / "journals.json").read_text("utf-8")), list)


def test_init_again_keeps_user_files_and_refreshes_the_guide(env, proj):
    (proj / "notes" / "brief.md").write_text("我的笔记", "utf-8")
    (proj / "arkit.toml").write_text('[roles]\ndefault = "mock"\n# mine\n', "utf-8")
    (proj / "AGENTS.md").write_text((proj / "AGENTS.md").read_text("utf-8") + "\nstale tail\n", "utf-8")
    (proj / "CLAUDE.md").write_text("# my own instructions\n", "utf-8")
    rc, r = jarkit(env, proj.parent, "init", str(proj))
    assert rc == 0
    assert (proj / "notes" / "brief.md").read_text("utf-8") == "我的笔记"
    assert "# mine" in (proj / "arkit.toml").read_text("utf-8")
    assert "stale tail" not in (proj / "AGENTS.md").read_text("utf-8")        # generated file: refreshed
    assert (proj / "CLAUDE.md").read_text("utf-8") == "# my own instructions\n"  # not ours: kept
    assert "CLAUDE.md" in r["kept"] and "AGENTS.md" in r["created"]


def test_init_copies_a_domain_pack(env, tmp_path):
    pack = tmp_path / "pack"
    (pack / "profiles" / "J1").mkdir(parents=True)
    (pack / "domain.md").write_text("# 我的领域\n", "utf-8")
    (pack / "journals.json").write_text('[{"id": "J1", "name": "J One", "family": "article"}]', "utf-8")
    (pack / "profiles" / "J1" / "profile.md").write_text("p", "utf-8")
    root = tmp_path / "withpack"
    assert arkit(env, tmp_path, "init", str(root), "--agent", "mock", "--domain", str(pack))[0] == 0
    assert (root / "domain" / "domain.md").read_text("utf-8") == "# 我的领域\n"      # the pack wins over the skeleton
    assert (root / "domain" / "profiles" / "J1" / "profile.md").is_file()
    assert json.loads((root / "domain" / "journals.json").read_text("utf-8"))[0]["id"] == "J1"


def test_caps_kinds_check(env, proj):
    rc, cards = jarkit(env, proj, "caps")
    assert rc == 0 and "alpha" in [c["id"] for c in cards]
    rc, card = jarkit(env, proj, "caps", "alpha")
    assert card["cannot_zh"] == ["不做任何科研"] and "_dir" not in card
    rc, raw, _ = arkit(env, proj, "caps")                  # the table carries what one needs to choose
    line = next(x for x in raw.splitlines() if "花费" in x)
    assert "1.0k–2.0k token" in line and "0.01–0.02 小时" in line and "confirm" in line
    assert "必须由用户自备的输入" in line
    r = subprocess.run([sys.executable, "-m", "arkit", "caps", "--json"], cwd=proj, env=env, capture_output=True)
    assert max(r.stdout) < 128 and "测试能力" in [c["title_zh"] for c in json.loads(r.stdout.decode("ascii"))]
    rc, out, _ = arkit(env, proj, "caps", "alpha")
    assert "不能做" in out and "confirm" in out and "cards/{name}.json" in out
    assert arkit(env, proj, "caps", "nosuch")[0] == 2
    rc, kinds = jarkit(env, proj, "kinds")
    assert "card" in kinds
    assert arkit(env, proj, "check", "card", "cards/c1.json")[0] == 0
    (proj / "cards" / "bad.json").write_text('{"card_id": "bad"}', "utf-8")
    rc, res = jarkit(env, proj, "check", "card", "cards/bad.json")
    assert rc == 1 and res["problems"]


# ------------------------------------------------------------------------------------------- plan commands

def test_plan_check_good_and_broken(env, proj):
    plan(proj)
    rc, out, _ = arkit(env, proj, "plan", "check", "p1")
    assert rc == 0 and "通过检查" in out and "s1.confirm" in out and "mock" in out
    assert (proj / ".arkit" / "plans" / "p1" / "check.json").is_file()
    rc, res = jarkit(env, proj, "plan", "check", "plans/p1.json")       # the file path works as well as the id
    assert rc == 0 and res["ok"] and res["totals"]["tokens"] == [2000, 4000]
    plan(proj, pid="p2", name="forbidden")                                # the capability's own check() says no
    rc, res = jarkit(env, proj, "plan", "check", "p2")
    assert rc == 1 and [e["code"] for e in res["errors"]] == ["cap_check"]
    bad = plan(proj, pid="p3")
    bad["steps"][1]["inputs"] = {"card": {"from": "s9.out"}}
    (proj / "plans" / "p3.json").write_text(json.dumps(bad), "utf-8")
    rc, out, _ = arkit(env, proj, "plan", "check", "p3")
    assert rc == 1 and "未通过检查" in out
    assert arkit(env, proj, "plan", "check", "nope")[0] == 2


def test_run_refuses_unapproved_and_changed_plans(env, proj):
    p = plan(proj)
    rc, out, err = arkit(env, proj, "run", "p1")
    assert rc == 2 and "批准" in err
    assert arkit(env, proj, "_worker", "p1")[0] == 2                      # the hidden door is locked too
    assert not (proj / ".arkit" / "plans" / "p1" / "state.json").exists()
    rc, rec = jarkit(env, proj, "plan", "approve", "p1", "--quote", "行，跑吧")
    assert rc == 0 and rec["quote"] == "行，跑吧" and len(rec["sha256"]) == 64
    rc, n = jarkit(env, proj, "next")
    assert [x["plan"] for x in n["ready_to_run"]] == ["p1"]
    p["budget"]["tokens_max"] = 5
    (proj / "plans" / "p1.json").write_text(json.dumps(p), "utf-8")
    rc, out, err = arkit(env, proj, "run", "p1")
    assert rc == 2 and "改过" in err
    assert arkit(env, proj, "_worker", "p1")[0] == 2
    rc, shown = jarkit(env, proj, "plan", "show", "p1")
    assert shown["approval"]["state"] == "changed"
    rc, n = jarkit(env, proj, "next")
    assert [x["plan"] for x in n["changed_since_approval"]] == ["p1"] and not n["awaiting_approval"]


# ------------------------------------------------------------------------------------------- end to end, offline

def test_background_run_gate_decide_done(env, proj):
    plan(proj, ask=True)
    assert arkit(env, proj, "plan", "approve", "p1", "--quote", "开始")[0] == 0
    rc, out, err = arkit(env, proj, "run", "p1")
    assert rc == 0 and "后台" in out, err
    st = wait_for(env, proj, "p1", {"paused"})
    assert [s["state"] for s in st["steps"]] == ["paused", "pending"]

    rc, n = jarkit(env, proj, "next")
    assert len(n["gates"]) == 1 and not n["nothing"]
    gate = n["gates"][0]
    assert gate["id"] == "p1.s1.confirm" and gate["options"] == ["go", "stop"] and gate["question"]
    # the step is played by the stand-in agent: the gate says so where the user reads it
    assert gate["mock"] is True and "MOCK RUN, synthetic content" in gate["title"]
    rc, out, _ = arkit(env, proj, "next")
    assert "准备好了，继续吗？" in out and "arkit decide p1.s1.confirm" in out and "MOCK RUN, synthetic content" in out
    assert arkit(env, proj, "decide", "p1.s1.nosuch", "go")[0] == 2
    assert not list((proj / ".arkit" / "gates").glob("*nosuch*"))         # a mistyped id leaves no lock file behind
    assert arkit(env, proj, "decide", "p1.s1.confirm", "maybe")[0] == 2   # not one of the options

    rc, d = jarkit(env, proj, "decide", "p1.s1.confirm", "2", "--note", "用户说先停一下看看")
    assert rc == 0 and d["choice"] == "stop" and d["resumed"]
    st = wait_for(env, proj, "p1", {"done"})
    assert [s["state"] for s in st["steps"]] == ["done", "done"]
    a1 = json.loads((proj / "cards" / "a1.json").read_text("utf-8"))
    a2 = json.loads((proj / "cards" / "a2.json").read_text("utf-8"))
    assert a1["title"] == "title from the mock agent" and a1["core"].endswith("/ stop")
    assert a2["core"].endswith("/ stop / go")                      # s2 read what s1 wrote
    # the step before the gate ran once, although the capability was entered twice
    assert (proj / ".arkit" / "plans" / "p1" / "steps" / "s1" / "prep.count").read_text("utf-8") == "x\n"

    rc, n = jarkit(env, proj, "next")
    assert n["gates"] == [] and [d["plan"] for d in n["deliverables"]] == ["p1"]
    assert {o["path"] for o in n["deliverables"][0]["outputs"]} == {"cards/a1.json", "cards/a2.json"}
    assert all(o.get("mock") is True for o in n["deliverables"][0]["outputs"])     # and so do the deliverables
    assert "MOCK RUN, synthetic content" in arkit(env, proj, "next")[1]
    rc, u = jarkit(env, proj, "usage", "p1")
    assert u["total"]["calls"] == 2 and {r["step"] for r in u["rows"]} == {"s1", "s2"}
    rc, out, _ = arkit(env, proj, "status")
    assert "完成" in out and "s2" in out
    rc, out, _ = arkit(env, proj, "run", "p1")                      # running a finished plan again redoes nothing
    assert rc == 0
    wait_for(env, proj, "p1", {"done"})
    assert jarkit(env, proj, "usage", "p1")[1]["total"]["calls"] == 2


def test_resume_after_the_worker_is_killed_in_the_middle(env, proj):
    plan(proj, sleep=60)
    assert arkit(env, proj, "plan", "approve", "p1", "--quote", "开始")[0] == 0
    assert arkit(env, proj, "run", "p1")[0] == 0
    sdir = proj / ".arkit" / "plans" / "p1" / "steps" / "s1"
    t0 = time.monotonic()
    while not (sdir / "slow.started").exists():
        assert time.monotonic() - t0 < 60, "the slow step never started"
        time.sleep(0.1)
    rc, st = jarkit(env, proj, "status", "p1")
    assert st["status"] == "running" and st["worker"]["alive"]
    rc, out, _ = arkit(env, proj, "run", "p1")                      # a second run attaches, it does not start twice
    assert rc == 0 and "没有重复启动" in out

    rc, r = jarkit(env, proj, "stop", "p1")                         # kills the worker inside the slow step
    assert rc == 0 and r["was_alive"] and r["stopped"]
    rc, st = jarkit(env, proj, "status", "p1")
    assert st["status"] == "stopped" and not st["worker"]["alive"]
    assert not (proj / "cards" / "a1.json").exists()
    rc, n = jarkit(env, proj, "next")
    assert [x["plan"] for x in n["resumable"]] == ["p1"] and "arkit run p1" in n["resumable"][0]["resume"]

    # the user shortens the wait: that changes the plan file, so the old approval no longer counts
    plan(proj, sleep=0)
    assert arkit(env, proj, "run", "p1")[0] == 2
    assert arkit(env, proj, "plan", "approve", "p1", "--quote", "改短了，继续")[0] == 0
    assert arkit(env, proj, "run", "p1")[0] == 0
    st = wait_for(env, proj, "p1", {"done"})
    assert [s["state"] for s in st["steps"]] == ["done", "done"]
    assert (proj / "cards" / "a2.json").is_file()
    assert (sdir / "prep.count").read_text("utf-8") == "x\n"        # work finished before the kill was not redone


def test_foreground_run_and_only(env, proj):
    plan(proj)
    assert arkit(env, proj, "plan", "approve", "p1", "--quote", "开始")[0] == 0
    rc, out, err = arkit(env, proj, "run", "p1", "--foreground")
    assert rc == 0 and "完成" in out, err
    assert arkit(env, proj, "run", "p1", "--only", "s9")[0] == 2
    rc, out, _ = arkit(env, proj, "usage")
    assert "合计" in out and "worker" in out


# ------------------------------------------------------------------------------------------- what `next` says

def test_bash_runs_the_prefix_the_guide_gives(env, proj):
    bash = shutil.which("bash")
    if not bash or "system32" in bash.lower():       # no bash, or the WSL launcher (another file system)
        pytest.skip("no native bash on this machine")
    guide = (proj / "AGENTS.md").read_text("utf-8")
    prefix = next(line for line in guide.splitlines() if line.endswith("-m arkit"))
    r = subprocess.run([bash, "-c", prefix + " --version"], capture_output=True, env=env, timeout=60)
    assert r.returncode == 0 and r.stdout.decode().startswith("arkit "), r.stderr


def test_next_sorts_idle_plans_by_what_the_check_says(env, proj):
    plan(proj, pid="ok1")
    plan(proj, pid="bad", name="forbidden")                               # fails the capability's own check
    p = plan(proj, pid="u1")
    p["steps"][0]["inputs"] = {"card": {"user": "用户自己的卡片", "path": "cards/mine.json"}}
    (proj / "plans" / "u1.json").write_text(json.dumps(p, ensure_ascii=False), "utf-8")
    rc, out, _ = arkit(env, proj, "plan", "approve", "u1", "--quote", "好")
    assert rc == 0 and "没到位" in out                                     # approved while the file is missing

    rc, n = jarkit(env, proj, "next")
    assert [x["plan"] for x in n["needs_fix"]] == ["bad"] and "forbidden" in n["needs_fix"][0]["errors"][0]
    assert [x["plan"] for x in n["awaiting_approval"]] == ["ok1"]          # only what can be approved
    assert [(x["plan"], x["approved"]) for x in n["waiting_for_files"]] == [("u1", True)]
    assert "cards/mine.json" in n["waiting_for_files"][0]["todos"][0]
    assert n["ready_to_run"] == []                                         # u1 would fail at once: not "ready"
    rc, out, _ = arkit(env, proj, "next")
    assert "没有通过检查的计划" in out and "等用户把文件准备好" in out
    assert not (proj / ".arkit" / "plans" / "bad" / "check.json").exists()  # next reads, it stores nothing

    (proj / "cards" / "mine.json").write_text(json.dumps({"card_id": "mine", "title": "t", "core": "q"}), "utf-8")
    rc, n = jarkit(env, proj, "next")
    assert [x["plan"] for x in n["ready_to_run"]] == ["u1"] and n["waiting_for_files"] == []


def test_a_finished_plan_that_gains_a_step_continues(env, proj):
    p = plan(proj)
    assert arkit(env, proj, "plan", "approve", "p1", "--quote", "开始")[0] == 0
    assert arkit(env, proj, "run", "p1")[0] == 0
    wait_for(env, proj, "p1", {"done"})
    rc, out, _ = arkit(env, proj, "run", "p1")
    assert rc == 0 and "全部完成" in out

    p["steps"].append({"id": "s3", "cap": "alpha", "inputs": {"card": {"from": "s2.out"}}, "params": {"name": "a3"}})
    (proj / "plans" / "p1.json").write_text(json.dumps(p, ensure_ascii=False), "utf-8")
    rc, n = jarkit(env, proj, "next")                                      # finished, then edited: say so
    assert [x["plan"] for x in n["changed_since_approval"]] == ["p1"] and n["changed_since_approval"][0]["note_zh"]
    assert n["deliverables"][0]["complete"] is False
    rc, out, _ = arkit(env, proj, "plan", "approve", "p1", "--quote", "加上第三步，开始")
    assert rc == 0 and "上一次" in out and "“开始”" in out                  # the earlier yes is shown, and kept
    rec = json.loads((proj / ".arkit" / "plans" / "p1" / "approval.json").read_text("utf-8"))
    assert rec["quote"] == "加上第三步，开始" and [h["quote"] for h in rec["history"]] == ["开始"]
    rc, n = jarkit(env, proj, "next")
    assert [x["plan"] for x in n["ready_to_run"]] == ["p1"]
    assert "加了或改了步骤，还没跑" in arkit(env, proj, "status", "p1")[1]

    rc, out, _ = arkit(env, proj, "run", "p1")                             # used to answer "nothing to run"
    assert rc == 0 and "后台启动" in out, out
    t0 = time.monotonic()
    while True:
        st = wait_for(env, proj, "p1", {"done"})
        if [s["state"] for s in st["steps"]] == ["done", "done", "done"]:
            break
        assert time.monotonic() - t0 < 60, st
        time.sleep(0.3)
    assert (proj / "cards" / "a3.json").is_file()
    assert jarkit(env, proj, "usage", "p1")[1]["total"]["calls"] == 3      # the two finished steps were not redone
    rc, n = jarkit(env, proj, "next")
    assert n["deliverables"][0]["complete"] and not n["ready_to_run"] and not n["changed_since_approval"]


def test_a_user_stop_at_the_budget_gate_is_not_a_failure_to_fix(env, proj):
    p = plan(proj)
    p["budget"]["tokens_max"] = 1                                          # used up by the first agent call
    (proj / "plans" / "p1.json").write_text(json.dumps(p, ensure_ascii=False), "utf-8")
    assert arkit(env, proj, "plan", "approve", "p1", "--quote", "开始")[0] == 0
    assert arkit(env, proj, "run", "p1")[0] == 0
    wait_for(env, proj, "p1", {"paused"})
    rc, n = jarkit(env, proj, "next")
    gid = n["gates"][0]["id"]
    assert gid.startswith("p1._plan.budget.")
    rc, d = jarkit(env, proj, "decide", gid, "stop")
    assert rc == 0
    wait_for(env, proj, "p1", {"failed"})
    rc, n = jarkit(env, proj, "next")
    assert n["failures"] == [] and [x["plan"] for x in n["stopped_by_user"]] == ["p1"]
    assert n["stopped_by_user"][0]["gate"] == gid and f"arkit decide {gid} continue --force" in n["stopped_by_user"][0]["how_zh"]
    rc, out, _ = arkit(env, proj, "next")
    assert "用户在预算关口选择了停止" in out and "修好后继续" not in out

    rc, d = jarkit(env, proj, "decide", gid, "continue", "--force")        # the way forward it names works
    assert rc == 0 and d["resumed"]
    st = wait_for(env, proj, "p1", {"done"})
    assert [s["state"] for s in st["steps"]] == ["done", "done"]
    assert jarkit(env, proj, "next")[1]["stopped_by_user"] == []


def test_caps_table_names_the_inputs_only_the_user_can_bring():
    from arkit import cli
    cards = {"a": {"id": "a", "inputs": [{"name": "d", "kind": "domain", "required": True},
                                         {"name": "c", "kind": "card", "required": True},
                                         {"name": "l", "kind": "library", "required": False}],
                   "outputs": [{"kind": "domain_built"}]},
             "b": {"id": "b", "inputs": [{"name": "d", "kind": "domain", "required": True}], "outputs": [{"kind": "card"}]}}
    assert cli._user_supplied(cards["a"], cards) == ["domain"]    # its own output does not count; b makes the card
    assert cli._user_supplied(cards["b"], cards) == []            # a's domain_built is accepted as a domain


def test_decide_an_unknown_gate_leaves_no_file(env, proj):
    rc, out, err = arkit(env, proj, "decide", "nope", "approve")
    assert rc == 2 and "没有名为" in err
    assert list((proj / ".arkit" / "gates").iterdir()) == []


def test_an_os_error_is_one_line_not_a_traceback(env, tmp_path):
    (tmp_path / "afile").write_text("x", "utf-8")
    rc, out, err = arkit(env, tmp_path, "init", str(tmp_path / "afile" / "sub"), "--agent", "mock")   # cannot be created
    assert rc == 2 and "Traceback" not in err and err.startswith("arkit: ") and len(err.strip().splitlines()) == 1


def test_main_reports_a_permission_error_with_the_path(monkeypatch, capsys):
    from arkit import cli

    def boom(a):
        raise PermissionError(13, "Permission denied", "/ro/sub")
    monkeypatch.setattr(cli, "cmd_kinds", boom)
    assert cli.main(["kinds"]) == 2
    assert capsys.readouterr().err.strip() == "arkit: 无法写入 /ro/sub: Permission denied"
