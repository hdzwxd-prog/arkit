"""arkit.plan: the check (SPEC 9, five groups), approval bound to the file's sha256, refusal to run.

Capabilities, agent detection and artifact checkers are injected, so these tests need no sibling module to work.
"""
import json
from pathlib import Path

import pytest

from arkit import plan as P

CARDS = {
    "build": {
        "id": "build", "title_zh": "建题",
        "inputs": [{"name": "card", "kind": "card", "required": True}],
        "outputs": [{"name": "problem", "kind": "problem", "path": "problems/{pid}"}],
        "params": [{"name": "pid", "type": "str"}, {"name": "tiers", "type": "int", "default": 2}],
        "gates": [{"id": "contract", "what_zh": "确认题面和打分方式", "when_zh": "题目包生成后"}],
        "roles": [{"role": "author", "tier": "strong", "access": "full"}],
        "cost": {"tokens": [1_000_000, 2_000_000], "hours": [1, 2], "basis_zh": "test"},
        "needs": {"python_extras": [], "tools": [], "network": False, "agent_access": "full"}, "resumable": True},
    "solve": {
        "id": "solve", "title_zh": "求解",
        "inputs": [{"name": "problem", "kind": "problem", "required": True},
                   {"name": "kb", "kind": "kb", "required": False}],
        "outputs": [{"name": "race", "kind": "race", "path": "runs/{pid}"}],
        "params": [{"name": "rounds_max", "type": "int", "default": 6},
                   {"name": "engine", "type": "str", "default": "a", "choices": ["a", "b"]}],
        "gates": [{"id": "stop", "what_zh": "是否提前结束", "when_zh": "三轮没有进步时"}],
        "roles": [{"role": "route", "tier": "strong", "access": "full"},
                  {"role": "judge", "tier": "cheap", "access": "read"}],
        "cost": {"tokens": [2_000_000, 8_000_000], "hours": [2, 12]},
        "needs": {"agent_access": "full"}, "resumable": True},
    "note": {
        "id": "note", "title_zh": "便笺", "approval": "optional",
        "inputs": [{"name": "card", "kind": "card", "required": True}],
        "outputs": [{"name": "out", "kind": "card", "path": "cards/{card_id}_note.json"}],
        "params": [], "gates": [], "roles": [], "cost": {"tokens": None, "hours": None},
        "needs": {"agent_access": "read"}, "resumable": True},
}
CONFIG = {"project": {"name": "t", "language": "zh"},
          "agents": {"main": {"cli": "claude"}, "cheapo": {"cli": "codex"}},
          "roles": {"default": "main", "solve.judge": "cheapo"},
          "access": {"max": "full"}, "budget": {"tokens_max": 0}}
DETECT = {"claude": {"found": True, "logged_in": True}, "codex": {"found": True, "logged_in": None},
          "agy": {"found": False}}
GOOD = {"plan_id": "p1", "goal_zh": "做一个题",
        "steps": [{"id": "s1", "cap": "build", "inputs": {"card": {"path": "cards/c1.json"}}, "params": {"pid": "p001"}},
                  {"id": "s2", "cap": "solve", "inputs": {"problem": {"from": "s1.problem"}},
                   "params": {"rounds_max": 3}}],
        "budget": {"tokens_max": 20_000_000}, "auto_gates": []}


@pytest.fixture
def proj(tmp_path):
    (tmp_path / "plans").mkdir()
    (tmp_path / "cards").mkdir()
    (tmp_path / "cards" / "c1.json").write_text(json.dumps({"card_id": "c1", "title": "t", "core": "q"}), "utf-8")
    return tmp_path


def write(root: Path, plan: dict) -> Path:
    f = root / "plans" / f"{plan['plan_id']}.json"
    f.write_text(json.dumps(plan, ensure_ascii=False), "utf-8")
    return f


def run_check(root, plan, *, config=CONFIG, detect=DETECT, artifacts=None, caps=None, **kw):
    return P.check(root, write(root, plan), config=config, cards=CARDS, detect=detect,
                   artifact_check=artifacts or (lambda kind, path, project=None: []),
                   cap_check=caps or (lambda cap, project, inputs, params: []), **kw)


def codes(res, what="errors"):
    return [e["code"] for e in res[what]]


def changed(**over):
    plan = json.loads(json.dumps(GOOD))
    for k, v in over.items():
        sid, _, field = k.partition("__")
        step = next(s for s in plan["steps"] if s["id"] == sid)
        step[field] = v
    return plan


# ------------------------------------------------------------------------------------------- a good plan

def test_good_plan_passes_and_is_stored(proj):
    res = run_check(proj, GOOD)
    assert res["ok"] and res["errors"] == []
    stored = json.loads((proj / ".arkit" / "plans" / "p1" / "check.json").read_text("utf-8"))
    assert stored["plan_sha256"] == P.sha256_file(proj / "plans" / "p1.json") == res["plan_sha256"]
    assert stored["needs_approval"] is True
    assert "无人值守" in stored["notice_zh"] and "shell" in stored["notice_zh"]


def test_totals_gates_and_resolved_paths(proj):
    res = run_check(proj, GOOD)
    assert res["totals"]["tokens"] == [3_000_000, 10_000_000]
    assert res["totals"]["hours"] == [3, 14]
    assert [(g["step"], g["id"]) for g in res["gates"]] == [("s1", "contract"), ("s2", "stop")]
    s1, s2 = res["steps"]
    assert s1["outputs"]["problem"] == {"kind": "problem", "path": "problems/p001"}
    assert s2["inputs"]["problem"]["path"] == "problems/p001"
    assert s2["outputs"]["race"]["path"] == "runs/p001"          # pid carried by the input artifact
    assert s2["params"] == {"rounds_max": 3, "engine": "a"}       # card defaults under the plan's params
    assert {r["role"]: r["cli"] for r in s2["roles"]} == {"route": "claude", "judge": "codex"}
    assert res["order"] == [["s1"], ["s2"]]


def test_auto_gates_are_marked(proj):
    plan = dict(GOOD, auto_gates=["s2.stop"])
    res = run_check(proj, plan)
    assert [g["auto"] for g in res["gates"]] == [False, True]


def test_unknown_cost_is_reported_not_invented(proj):
    plan = {"plan_id": "p1", "steps": [{"id": "n", "cap": "note", "inputs": {"card": {"path": "cards/c1.json"}}}]}
    res = run_check(proj, plan)
    # no figure at all is "unknown" (None), never a sum that reads as zero tokens
    assert res["ok"] and res["totals"]["tokens"] is None and res["totals"]["tokens_unknown_steps"] == ["n"]
    assert res["totals"]["hours"] is None and "token 未知" in P.render(res)
    assert "cost_unknown" in codes(res, "warnings")
    assert res["steps"][0]["outputs"]["out"]["path"] == "cards/c1_note.json"


def test_budget_below_estimate_is_a_warning(proj):
    res = run_check(proj, dict(GOOD, budget={"tokens_max": 5_000_000}))
    assert res["ok"] and "budget_low" in codes(res, "warnings")


def test_render_is_plain_chinese(proj):
    text = P.render(run_check(proj, GOOD))
    for piece in ("步骤", "合计", "3.0M–10.0M token", "需要你决定的关口", "s1.contract", "等待用户批准", "无人值守"):
        assert piece in text


# ------------------------------------------------------------------------------------------- group 1

def test_unknown_capability(proj):
    res = run_check(proj, changed(s2__cap="nosuch"))
    assert not res["ok"] and "cap_unknown" in codes(res)


def test_required_input_without_source(proj):
    res = run_check(proj, changed(s2__inputs={}))
    assert "input_missing" in codes(res)


def test_input_name_the_card_does_not_have(proj):
    res = run_check(proj, changed(s1__inputs={"card": {"path": "cards/c1.json"}, "extra": {"path": "x"}}))
    assert "input_unknown" in codes(res)


def test_from_must_point_to_an_earlier_step(proj):
    plan = json.loads(json.dumps(GOOD))
    plan["steps"].reverse()
    assert "from_unknown" in codes(run_check(proj, plan))
    assert "from_unknown" in codes(run_check(proj, changed(s2__inputs={"problem": {"from": "s2.race"}})))


def test_from_unknown_output_and_wrong_kind(proj):
    assert "from_output" in codes(run_check(proj, changed(s2__inputs={"problem": {"from": "s1.nope"}})))
    plan = json.loads(json.dumps(GOOD))
    plan["steps"].append({"id": "s3", "cap": "solve", "inputs": {"problem": {"from": "s2.race"}}})
    assert "from_kind" in codes(run_check(proj, plan))


def test_bad_source_shape_and_duplicate_ids(proj):
    assert "input_source" in codes(run_check(proj, changed(s1__inputs={"card": "cards/c1.json"})))
    plan = json.loads(json.dumps(GOOD))
    plan["steps"][1]["id"] = "s1"
    assert "step_id_dup" in codes(run_check(proj, plan))


def test_plan_file_must_sit_in_plans_under_its_id(proj):
    f = proj / "elsewhere.json"
    f.write_text(json.dumps(GOOD), "utf-8")
    res = P.check(proj, f, config=CONFIG, cards=CARDS, detect=DETECT,
                  artifact_check=lambda *a, **k: [], cap_check=lambda *a, **k: [])
    assert "plan_file_place" in codes(res)


def test_load_rejects_garbage(proj):
    f = proj / "plans" / "bad.json"
    f.write_text("{not json", "utf-8")
    with pytest.raises(P.PlanError):
        P.load(f)
    f.write_text(json.dumps({"plan_id": "../x", "steps": []}), "utf-8")
    with pytest.raises(P.PlanError):
        P.load(f)


# ------------------------------------------------------------------------------------------- group 2

def test_missing_path_is_a_todo_then_an_error_at_run_time(proj):
    plan = changed(s1__inputs={"card": {"user": "用户自己写的选题卡片", "path": "cards/mine.json"}})
    res = run_check(proj, plan)
    assert res["ok"] and [t["path"] for t in res["todos"]] == ["cards/mine.json"]
    assert "用户自己写的选题卡片" in res["todos"][0]["what_zh"]
    res = run_check(proj, plan, for_run=True)
    assert not res["ok"] and "path_missing" in codes(res)


def test_user_short_form_is_a_path(proj):
    res = run_check(proj, changed(s1__inputs={"card": {"user": "cards/c1.json"}}))
    assert res["ok"] and res["todos"] == [] and res["steps"][0]["inputs"]["card"]["source"] == "user"


def test_existing_path_must_be_a_valid_artifact(proj):
    seen = []

    def artifacts(kind, path, project=None):
        seen.append((kind, Path(path).name))
        return ["缺少必填字段 core"]

    res = run_check(proj, GOOD, artifacts=artifacts)
    assert seen == [("card", "c1.json")] and "artifact_invalid" in codes(res)
    assert "core" in res["errors"][0]["msg_zh"]


def test_path_may_not_leave_the_project(proj):
    assert "path_bad" in codes(run_check(proj, changed(s1__inputs={"card": {"path": "../c1.json"}})))


# ------------------------------------------------------------------------------------------- group 3

def test_params_are_known_and_typed(proj):
    assert "param_type" in codes(run_check(proj, changed(s2__params={"rounds_max": "many"})))
    assert "param_type" in codes(run_check(proj, changed(s2__params={"rounds_max": True})))
    assert "param_unknown" in codes(run_check(proj, changed(s2__params={"turbo": 1})))
    assert "param_choice" in codes(run_check(proj, changed(s2__params={"engine": "z"})))


def test_output_placeholder_needs_a_value(proj):
    res = run_check(proj, changed(s1__params={}))
    assert "output_path" in codes(res) and "pid" in " ".join(e["msg_zh"] for e in res["errors"])


def test_capability_check_blocks_or_is_deferred(proj):
    def caps(cap, project, inputs, params):
        assert all(isinstance(p, Path) for p in inputs.values())
        return [f"{cap} 的前提不满足"]

    res = run_check(proj, GOOD, caps=caps)
    assert [e["step"] for e in res["errors"] if e["code"] == "cap_check"] == ["s1"]   # its input is on disk
    assert [w["step"] for w in res["warnings"] if w["code"] == "cap_check_deferred"] == ["s2"]  # upstream pending


def test_capability_check_crash_is_reported(proj):
    def caps(cap, project, inputs, params):
        raise RuntimeError("boom")

    assert "cap_check" in codes(run_check(proj, GOOD, caps=caps))


# ------------------------------------------------------------------------------------------- group 4

def test_role_without_profile(proj):
    cfg = dict(CONFIG, roles={"solve.judge": "cheapo"})
    assert "role_profile" in codes(run_check(proj, GOOD, config=cfg))
    cfg = dict(CONFIG, roles={"default": "ghost"})
    assert "profile_unknown" in codes(run_check(proj, GOOD, config=cfg))


def test_profile_named_after_a_cli_needs_no_declaration(proj):
    cfg = dict(CONFIG, agents={}, roles={"default": "claude"})
    assert run_check(proj, GOOD, config=cfg)["ok"]


def test_cli_not_installed_is_an_error_not_logged_in_a_warning(proj):
    res = run_check(proj, GOOD, detect={"claude": {"found": False}, "codex": {"found": True, "logged_in": False}})
    assert "cli_missing" in codes(res) and "cli_login" in codes(res, "warnings")


def test_access_above_the_project_maximum(proj):
    cfg = dict(CONFIG, access={"max": "write"})
    res = run_check(proj, GOOD, config=cfg)
    assert "access" in codes(res) and "full" in res["errors"][0]["msg_zh"]


def test_mock_cli_is_flagged(proj):
    cfg = dict(CONFIG, roles={"default": "mock"})
    res = run_check(proj, GOOD, config=cfg, detect={})
    assert res["ok"] and "mock_cli" in codes(res, "warnings")


def test_missing_tool_and_package_are_warnings(proj, monkeypatch):
    cards = json.loads(json.dumps(CARDS))
    cards["build"]["needs"].update(tools=["latex"], python_extras=["no_such_pkg_xyz（只在画图时）"])
    monkeypatch.setattr(P.shutil, "which", lambda name: None)
    f = write(proj, GOOD)
    res = P.check(proj, f, config=CONFIG, cards=cards, detect=DETECT, artifact_check=lambda *a, **k: [],
                  cap_check=lambda *a, **k: [])
    assert res["ok"] and {"tool_missing", "package_missing"} <= set(codes(res, "warnings"))
    assert any("no_such_pkg_xyz" in w["msg_zh"] and ".tex" not in w["msg_zh"] for w in res["warnings"])
    assert any(".tex" in w["msg_zh"] for w in res["warnings"])


# ------------------------------------------------------------------------------------------- approval

def test_approval_binds_the_file_content(proj):
    f = write(proj, GOOD)
    kw = dict(config=CONFIG, cards=CARDS, detect=DETECT, artifact_check=lambda *a, **k: [],
              cap_check=lambda *a, **k: [])
    assert P.approval_state(proj, f)["state"] == "none"
    with pytest.raises(P.PlanError, match="批准"):
        P.require_runnable(proj, f, **kw)
    rec = P.approve(proj, f, "  可以，开始吧  ", **kw)
    assert rec["sha256"] == P.sha256_file(f) and rec["quote"] == "可以，开始吧"
    stored = json.loads((proj / ".arkit" / "plans" / "p1" / "approval.json").read_text("utf-8"))
    assert stored["sha256"] == rec["sha256"] and stored["quote"] == "可以，开始吧"
    assert P.approval_state(proj, f)["state"] == "approved"
    assert P.require_runnable(proj, f, **kw)["ok"]
    assert P.worker_refusal(proj, f) is None

    plan = dict(GOOD, budget={"tokens_max": 99})
    f.write_text(json.dumps(plan), "utf-8")
    assert P.approval_state(proj, f)["state"] == "changed"
    assert P.worker_refusal(proj, f)                      # the stored check no longer describes the file
    with pytest.raises(P.PlanError, match="改过"):
        P.require_runnable(proj, f, **kw)


def test_approve_needs_a_quote_and_a_passing_check(proj):
    f = write(proj, GOOD)
    kw = dict(config=CONFIG, cards=CARDS, detect=DETECT, artifact_check=lambda *a, **k: [],
              cap_check=lambda *a, **k: [])
    with pytest.raises(P.PlanError, match="quote"):
        P.approve(proj, f, "   ", **kw)
    f = write(proj, changed(s2__cap="nosuch"))
    with pytest.raises(P.PlanError, match="错误"):
        P.approve(proj, f, "好", **kw)
    assert not (proj / ".arkit" / "plans" / "p1" / "approval.json").exists()


def test_run_refuses_a_plan_whose_check_fails(proj):
    f = write(proj, changed(s1__inputs={"card": {"path": "cards/absent.json"}}))
    kw = dict(config=CONFIG, cards=CARDS, detect=DETECT, artifact_check=lambda *a, **k: [],
              cap_check=lambda *a, **k: [])
    P.approve(proj, f, "好", **kw)            # approving with an open to-do is allowed
    with pytest.raises(P.PlanError, match="absent.json"):
        P.require_runnable(proj, f, **kw)     # running is not


def test_needs_approval_false_only_when_every_card_says_optional(proj):
    kw = dict(config=CONFIG, cards=CARDS, detect=DETECT, artifact_check=lambda *a, **k: [],
              cap_check=lambda *a, **k: [])
    cheap = {"plan_id": "p1", "steps": [{"id": "n", "cap": "note", "inputs": {"card": {"path": "cards/c1.json"}}}]}
    f = write(proj, cheap)
    res = P.check(proj, f, **kw)
    assert res["needs_approval"] is False
    assert P.require_runnable(proj, f, **kw)["ok"]          # no approval record, still runnable
    assert P.worker_refusal(proj, f) is None
    mixed = dict(cheap, steps=cheap["steps"] + [
        {"id": "s1", "cap": "build", "inputs": {"card": {"from": "n.out"}}, "params": {"pid": "p9"}}])
    f = write(proj, mixed)
    assert P.check(proj, f, **kw)["needs_approval"] is True
    with pytest.raises(P.PlanError):
        P.require_runnable(proj, f, **kw)


def test_a_broken_plan_never_counts_as_cheap(proj):
    res = run_check(proj, {"plan_id": "p1", "steps": [{"id": "n", "cap": "nosuch"}]})
    assert res["needs_approval"] is True
    assert P.worker_refusal(proj, proj / "plans" / "p1.json")


# ------------------------------------------------------------------------------------------- structure helpers

def test_levels_group_independent_steps():
    plan = {"steps": [{"id": "a"}, {"id": "b"}, {"id": "c", "inputs": {"x": {"from": "a.o"}, "y": {"from": "b.o"}}}]}
    assert P.levels(plan) == [["a", "b"], ["c"]]
    with pytest.raises(P.PlanError):
        P.levels({"steps": [{"id": "a", "inputs": {"x": {"from": "b.o"}}}, {"id": "b", "inputs": {"x": {"from": "a.o"}}}]})


def test_load_cards_reads_directories_and_survives_a_broken_card(tmp_path):
    (tmp_path / "ok").mkdir()
    (tmp_path / "ok" / "card.json").write_text(json.dumps({"title_zh": "好"}), "utf-8")
    (tmp_path / "broken").mkdir()
    (tmp_path / "broken" / "card.json").write_text("{", "utf-8")
    cards = P.load_cards([tmp_path])
    assert cards["ok"]["id"] == "ok" and "_error" in cards["broken"]
    assert "_dir" not in P.public_card(cards["ok"])


def test_locate_accepts_id_and_path(proj):
    f = write(proj, GOOD)
    assert P.locate(proj, "p1") == f.resolve() == P.locate(proj, "plans/p1.json") == P.locate(proj, str(f))
    with pytest.raises(P.PlanError):
        P.locate(proj, "nope")


# ------------------------------------------------------------------------------------------- the profile's bin

detect_asked: list = []      # the `only=` of every fake detect call: which CLIs the check asked to probe


def fake_detect(good: str):
    """An `arkit.agents.detect` for a machine where no CLI is on PATH and only `good` exists as a binary."""
    calls = []
    detect_asked.clear()

    def detect(bins=None, only=None):
        calls.append(dict(bins or {}))
        detect_asked.append(only)
        return {c: {"found": (bins or {}).get(c) == good, "path": (bins or {}).get(c) or "", "logged_in": None}
                for c in ("claude", "codex", "agy")} | {"mock": {"found": True}}
    return detect, calls


def test_the_configured_bin_is_what_the_check_looks_for(proj, monkeypatch):
    agents = pytest.importorskip("arkit.agents")
    detect, calls = fake_detect("/opt/x/claude")
    monkeypatch.setattr(agents, "detect", detect)
    cfg = dict(CONFIG, agents={"main": {"cli": "claude", "bin": "/opt/x/claude"},
                               "cheapo": {"cli": "claude", "bin": "/nowhere/claude"}})
    res = run_check(proj, GOOD, config=dict(cfg, roles={"default": "main"}), detect=None)
    assert res["ok"], res["errors"]                        # reachable only through bin: found, as the engine would
    assert {"claude": "/opt/x/claude"} in calls
    res = run_check(proj, GOOD, config=cfg, detect=None)   # two profiles of one CLI, two binaries: each is probed
    assert codes(res) == ["cli_missing"] and "/nowhere/claude" in res["errors"][0]["msg_zh"]
    res = run_check(proj, GOOD, config=CONFIG, detect=None)    # no bin: auto-detection, which finds nothing here
    assert codes(res) == ["cli_missing", "cli_missing"]
    # only the CLIs the plan's roles use are started: an unused, slow install must not cost its probe time
    assert detect_asked[-1] == ["claude", "codex"] and all("agy" not in (a or ["agy"]) for a in detect_asked)


def test_the_detect_cache_does_not_answer_for_another_bin(proj, monkeypatch):
    agents = pytest.importorskip("arkit.agents")
    detect, calls = fake_detect("/opt/x/claude")
    monkeypatch.setattr(agents, "detect", detect)
    good = dict(CONFIG, agents={"main": {"cli": "claude", "bin": "/opt/x/claude"}}, roles={"default": "main"})
    assert run_check(proj, GOOD, config=good, detect=None)["ok"]
    n = len(calls)
    assert run_check(proj, GOOD, config=good, detect=None)["ok"] and len(calls) == n      # reused
    bad = dict(good, agents={"main": {"cli": "claude", "bin": "/typo/claude"}})
    assert codes(run_check(proj, GOOD, config=bad, detect=None)) == ["cli_missing"]       # not the cached yes


def test_approving_again_keeps_the_earlier_quotes(proj):
    f = write(proj, GOOD)
    kw = dict(config=CONFIG, cards=CARDS, detect=DETECT, artifact_check=lambda *a, **k: [],
              cap_check=lambda *a, **k: [])
    assert P.approve(proj, f, "好", **kw)["history"] == []
    P.approve(proj, f, "再确认一次", **kw)
    rec = P.approve(proj, f, "第三次", **kw)
    assert rec["quote"] == "第三次" and [h["quote"] for h in rec["history"]] == ["好", "再确认一次"]
    assert P.approval_state(proj, f)["state"] == "approved"


# ------------------------------------------------------------- the integrator's fixes (review of 2026-12)

def test_a_cli_that_does_not_answer_is_one_error_naming_it(proj):
    slow = dict(DETECT, codex={"found": True, "path": "/opt/y/codex", "logged_in": None, "timed_out": True})
    res = run_check(proj, GOOD, detect=slow)
    assert codes(res) == ["cli_timeout"]
    assert "codex" in res["errors"][0]["msg_zh"] and "/opt/y/codex" in res["errors"][0]["msg_zh"]


def test_auto_gates_warn_and_need_the_users_word(proj):
    plan = dict(GOOD, auto_gates=["s2.stop", "budget", "*", "nosuch"])
    res = run_check(proj, plan)
    assert res["ok"] and res["auto_gates"] == ["s2.stop", "budget", "*", "nosuch"]
    w = next(x for x in res["warnings"] if x["code"] == "auto_gates")["msg_zh"]
    assert "s2.stop" in w and "budget" in w and "nosuch" in w and "--allow-auto-gates" in w
    assert "不问用户" in P.render(res)
    kw = dict(config=CONFIG, cards=CARDS, detect=DETECT, artifact_check=lambda *a, **k: [],
              cap_check=lambda *a, **k: [])
    f = proj / "plans" / "p1.json"
    with pytest.raises(P.PlanError, match="allow-auto-gates"):
        P.approve(proj, f, "好", **kw)
    assert not P.approval_path(proj, "p1").is_file()            # a refusal leaves no approval behind
    rec = P.approve(proj, f, "这几处不用问我", allow_auto_gates=True, **kw)
    assert rec["auto_gates"] == ["s2.stop", "budget", "*", "nosuch"]
    assert run_check(proj, GOOD)["auto_gates"] == [] and "auto_gates" not in codes(run_check(proj, GOOD), "warnings")


def test_auto_gates_take_away_the_no_approval_shortcut(proj):
    plan = {"plan_id": "p1", "steps": [{"id": "n", "cap": "note", "inputs": {"card": {"path": "cards/c1.json"}}}]}
    assert run_check(proj, plan)["needs_approval"] is False
    assert run_check(proj, dict(plan, auto_gates=["*"]))["needs_approval"] is True


def test_numbered_gates_match_only_their_own_spelling(proj):
    cards = json.loads(json.dumps(CARDS))
    cards["solve"]["gates"] = [{"id": "decisions.r<k>", "what_zh": "x", "when_zh": "y"},
                               {"id": "stop", "what_zh": "x", "when_zh": "y"}]
    def auto(names):
        res = P.check(proj, write(proj, dict(GOOD, auto_gates=names)), config=CONFIG, cards=cards, detect=DETECT,
                      artifact_check=lambda *a, **k: [], cap_check=lambda *a, **k: [])
        return [g["auto"] for g in res["gates"] if g["step"] == "s2"]
    assert auto(["decisions.r1"]) == [True, False]
    assert auto(["decisions"]) == [False, False]      # the engine matches whole names: a bare stem answers nothing
    assert auto(["s2.stop"]) == [False, True] and auto(["stopx"]) == [False, False]


UNMEASURED = dict(CARDS, blind={
    "id": "blind", "title_zh": "没量过", "inputs": [{"name": "card", "kind": "card", "required": True}],
    "outputs": [{"name": "out", "kind": "card", "path": "cards/{card_id}_b.json"}], "params": [], "gates": [],
    "roles": [{"role": "w", "tier": "strong", "access": "full"}], "cost": {"tokens": None, "hours": None},
    "needs": {"agent_access": "full"}, "resumable": True})


def blind_check(proj, plan, config=CONFIG):
    return P.check(proj, write(proj, plan), config=config, cards=UNMEASURED, detect=DETECT,
                   artifact_check=lambda *a, **k: [], cap_check=lambda *a, **k: [])


def test_an_unmeasured_step_on_a_real_cli_needs_a_token_limit(proj):
    plan = {"plan_id": "p1", "steps": [{"id": "b", "cap": "blind", "inputs": {"card": {"path": "cards/c1.json"}}}]}
    res = blind_check(proj, plan)
    assert codes(res) == ["cost_unknown_no_cap"] and "budget.tokens_max" in res["errors"][0]["msg_zh"]
    assert res["totals"]["tokens"] is None
    assert blind_check(proj, dict(plan, budget={"tokens_max": 1_000_000}))["ok"]
    assert blind_check(proj, plan, config=dict(CONFIG, budget={"tokens_max": 500_000}))["ok"]    # project-wide limit
    mock = dict(CONFIG, agents={"main": {"cli": "mock"}}, roles={"default": "main"})
    assert blind_check(proj, plan, config=mock)["ok"]              # a stand-in spends nothing


def test_degraded_runs_are_said_before_approval(proj):
    said = []
    def warnings(cap, project, inputs, params):
        said.append(cap)
        return ["本机没有 LaTeX：只交付 .tex"] if cap == "solve" else []
    res = run_check(proj, GOOD, cap_warnings=warnings)
    w = [x for x in res["warnings"] if x["code"] == "cap_degraded"]
    assert res["ok"] and [(x["step"], x["group"]) for x in w] == [("s2", 3)] and "LaTeX" in w[0]["msg_zh"]
    def boom(cap, project, inputs, params):
        raise RuntimeError("x")
    assert "cap_warnings_failed" in codes(run_check(proj, GOOD, cap_warnings=boom), "warnings")


def test_after_an_edit_only_the_steps_still_to_run_are_estimated(proj):
    from arkit import engine
    assert run_check(proj, GOOD)["totals"]["remaining"] is None                 # never ran: nothing to subtract
    st = proj / ".arkit" / "plans" / "p1" / "state.json"
    s1, s2 = GOOD["steps"]
    st.write_text(json.dumps({"steps": {"s1": {"state": "done", "cap": "build", "sig": engine.step_sig(s1)},
                                        "s2": {"state": "done", "cap": "solve", "sig": engine.step_sig(s2)}}}),
                  "utf-8")
    assert run_check(proj, GOOD)["totals"]["remaining"] is None                 # all finished: nothing left
    res = run_check(proj, changed(s2__params={"rounds_max": 5}))
    rem = res["totals"]["remaining"]
    assert rem["steps"] == ["s2"] and rem["done_steps"] == ["s1"]
    assert rem["tokens"] == [2_000_000, 8_000_000] and rem["hours"] == [2, 12]
    assert res["totals"]["tokens"] == [3_000_000, 10_000_000]                   # the whole plan stays visible
    text = P.render(res)
    assert "还要跑的步骤" in text and "已完成、不会重跑" in text
    res = run_check(proj, changed(s1__params={"pid": "p002"}))                  # an edited step drags its readers
    assert res["totals"]["remaining"] is None                                   # nothing is finished any more

